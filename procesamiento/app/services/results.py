"""Archivos de cada analisis. El original de la IA no se modifica; el UFC usa la versión seleccionada.

Cada analisis vive en resultados/api/<id>/:
- foto_original.jpg y foto_resultado.json: lo que vio y conto la IA. integridad.json guarda sus huellas SHA-256 al analizar,
  para detectar si alguien los edita despues.
- revisiones.jsonl: cada revision de especialista, una por linea, sin sobrescribir las anteriores (auditoria).
  revision.json repite la ultima para leerla rapido.
- muestra.json y ufc.json: datos de la muestra y ultimo calculo de UFC.
- cambios.jsonl: registro de cambios de la placa (analisis, datos de muestra, UFC, revisiones), solo se agrega.
  Cada linea guarda la huella SHA-256 de la anterior: si alguien edita o borra una linea, la cadena se rompe.
Ademas, historial.jsonl registra cada calculo de UFC guardado, sin sobrescribir los anteriores."""
from datetime import datetime
from pathlib import Path
import csv,hashlib,io,json,math,re,sqlite3,threading
from contextlib import closing
from PIL import Image
from app.config import RESULT_FILES
from app.schemas.results import PlateUfc,Review
from app.schemas.samples import Dilution,Plate,UfcInput
from app.services.ufc import calcular_ufc
from app.services.xlsx import build_xlsx

class ResultNotFound(Exception):pass
class SequenceExhausted(Exception):pass

THUMB_SIDE=360
HISTORY_LOG='historial.jsonl'
REVIEW_LOG='revisiones.jsonl'
CHANGE_LOG='cambios.jsonl'
GENESIS='0'*64
SAMPLE_FIELDS=('code','sample_type','notes')
SEALED_FILES=('foto_original.jpg','foto_resultado.json')
MATCH_TOLERANCE_PX=1.0  # un centro revisado a menos de 1 px de una deteccion de la IA es esa misma colonia
CSV_COLUMNS=(('version','review_number'),('fecha_analisis','analyzed_at'),('id_analisis','analysis_id'),('codigo_muestra','code'),('tipo_muestra','sample_type'),
    ('responsable','responsible'),('colonias_ia','automatic_count'),('colonias_especialista','specialist_count'),
    ('diferencia_especialista','specialist_difference'),('revisiones_especialista','specialist_reviews'),('revisado_por','reviewer'),
    ('colonias_usadas_ufc','count'),('origen_conteo_ufc','count_source'),('dilucion','dilution'),('volumen_sembrado_ml','volume_ml'),
    ('placa_duplicada_manual','duplicate_count'),('unidad','unit'),('ufc','value'),('ufc_reportado','reported'),('log10_ufc','log10'),
    ('en_rango_contable','in_range'),('observaciones','notes'),('integridad','integrity'),('registro_cambios','change_log'),
    ('ufc_guardado','saved_at'))

def _valid_id(analysis_id):
    return bool(re.fullmatch(r'[A-Z][0-9]{4}|[0-9a-f]{32}',analysis_id))

def _now():return datetime.now().isoformat(timespec='seconds')

def _iso(timestamp):return datetime.fromtimestamp(timestamp).isoformat(timespec='seconds')

def _analyzed_at(original,path):
    """Fecha guardada en el resultado; los analisis anteriores a ese campo usan la fecha del archivo."""
    return original.get('analyzed_at') or _iso(path.stat().st_mtime)

def compare_centers(detections,centers):
    """Compara la revision con las detecciones de la IA: cuantas conserva, cuantas agrega y cuantas quita."""
    free=[(d['x'],d['y']) for d in detections]
    matched=0
    for c in centers:
        best=None
        for i,(x,y) in enumerate(free):
            d=math.hypot(x-c.x,y-c.y)
            if d<=MATCH_TOLERANCE_PX and (best is None or d<best[0]):best=(d,i)
        if best:free.pop(best[1]);matched+=1
    return {'matched':matched,'added':len(centers)-matched,'removed':len(detections)-matched}

def _chain_hash(event):
    """Huella de un cambio: SHA-256 del cambio (sin su propia huella) en JSON canonico; incluye la huella anterior."""
    body={k:v for k,v in event.items() if k!='hash'}
    return hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')).hexdigest()

def verify_chain(events):
    """('ok', None) si cada cambio conserva su huella y la del anterior; ('roto', n) en el primer cambio alterado."""
    prev=GENESIS
    for i,event in enumerate(events,1):
        if event.get('n')!=i or event.get('prev')!=prev or event.get('hash')!=_chain_hash(event):return 'roto',i
        prev=event['hash']
    return 'ok',None

def sample_changes(before,after):
    """Campos de la muestra que cambian: {campo: [antes, despues]}. Sin datos previos, todo es registro inicial."""
    before=before or {}
    return {k:[before.get(k,''),after.get(k,'')] for k in SAMPLE_FIELDS if (before.get(k) or '')!=(after.get(k) or '')}

class ResultStore:
    def __init__(self,root):
        self.root=Path(root);self._lock=threading.Lock();self._digests={}

    def new_folder(self):
        # Reserva persistente compartida entre procesos y dispositivos; nunca reutiliza IDs.
        self.root.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.root/'secuencia.sqlite3',timeout=30)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS counter (id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL)')
            row=db.execute('SELECT value FROM counter WHERE id=1').fetchone()
            if row is None:
                existing=[(ord(p.name[0])-ord('A'))*9999+int(p.name[1:]) for p in self.root.iterdir()
                          if re.fullmatch(r'[A-Z][0-9]{4}',p.name)]
                value=max(existing,default=0)
            else:value=row[0]
            while value<26*9999:
                value+=1
                letter,number=divmod(value-1,9999)
                ident=f'{chr(ord("A")+letter)}{number+1:04d}'
                folder=self.root/ident
                try:folder.mkdir()
                except FileExistsError:continue
                db.execute('INSERT OR REPLACE INTO counter (id,value) VALUES (1,?)',(value,))
                return ident,folder
            raise SequenceExhausted('Se agotaron los identificadores disponibles hasta Z9999')

    def path(self,analysis_id,name):
        if not _valid_id(analysis_id) or name not in RESULT_FILES:raise ResultNotFound
        path=self.root/analysis_id/name
        if name=='miniatura.jpg' and not path.is_file():self._make_thumbnail(analysis_id,path)
        if not path.is_file():raise ResultNotFound
        return path

    def _make_thumbnail(self,analysis_id,path):
        """Miniatura para el historial: la foto original puede pesar varios MB."""
        original=self.root/analysis_id/'foto_original.jpg'
        with self._lock:
            if path.is_file() or not original.is_file():return
            with Image.open(original) as image:
                image.thumbnail((THUMB_SIDE,THUMB_SIDE))
                image.convert('RGB').save(path,'JPEG',quality=82)

    def _read(self,analysis_id,name):
        return json.loads(self.path(analysis_id,name).read_text(encoding='utf-8'))

    def _read_optional(self,analysis_id,name):
        try:return self._read(analysis_id,name)
        except ResultNotFound:return None

    # --- Integridad ---------------------------------------------------------------------------------------------

    def _digest(self,path):
        """SHA-256 de un archivo; se recalcula solo si cambia su fecha o tamano."""
        stat=path.stat();key=(str(path),stat.st_mtime_ns,stat.st_size)
        if key not in self._digests:
            with path.open('rb') as handle:self._digests[key]=hashlib.file_digest(handle,'sha256').hexdigest()
        return self._digests[key]

    def seal(self,analysis_id,uploaded_by=None):
        """Registra las huellas de la foto y del resultado de la IA justo despues de analizar, y abre el registro de cambios.
        uploaded_by: cuenta que subio la foto (con cuentas); el conteo sigue firmado por la IA."""
        folder=self.root/analysis_id
        record={'algorithm':'sha256','sealed_at':_now(),'files':{name:self._digest(folder/name) for name in SEALED_FILES}}
        original=self._read(analysis_id,'foto_resultado.json')
        with self._lock:
            (folder/'integridad.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
            data={'count':original.get('count'),'sealed':record['files']}
            if uploaded_by:data['uploaded_by']=uploaded_by
            self._append_event(analysis_id,'analisis','IA',data)
        return record

    def integrity(self,analysis_id):
        """'ok' si la foto y el resultado de la IA siguen como al analizar, 'modificado' si no, 'sin_sello' en analisis antiguos."""
        seal=self._read_optional(analysis_id,'integridad.json')
        if not seal:return 'sin_sello'
        folder=self.root/analysis_id
        for name,expected in seal.get('files',{}).items():
            path=folder/name
            if not path.is_file() or self._digest(path)!=expected:return 'modificado'
        return 'ok'

    # --- Registro de cambios de la placa (solo se agrega, encadenado) ------------------------------------------

    def change_events(self,analysis_id):
        path=self.root/analysis_id/CHANGE_LOG
        if not path.is_file():return []
        out=[]
        for line in path.read_text(encoding='utf-8').splitlines():
            try:out.append(json.loads(line))
            except ValueError:out.append({'type':'ilegible'})  # una linea danada rompe la cadena a proposito
        return out

    def _append_event(self,analysis_id,kind,by,data):
        """Agrega un cambio al registro de la placa. Llamar con self._lock tomado."""
        events=self.change_events(analysis_id)
        event={'n':len(events)+1,'at':_now(),'type':kind,'by':by or 'sin nombre','data':data,
               'prev':events[-1].get('hash',GENESIS) if events else GENESIS}
        event['hash']=_chain_hash(event)
        with open(self.root/analysis_id/CHANGE_LOG,'a',encoding='utf-8') as log:log.write(json.dumps(event,ensure_ascii=False)+'\n')
        return event

    def change_log_status(self,analysis_id):
        events=self.change_events(analysis_id)
        return verify_chain(events)[0] if events else 'sin_registro'

    def changes(self,analysis_id):
        """Historial de cambios de la placa con su verificacion. Placas anteriores al registro: se reconstruye con
        los archivos que existen (marcado 'sin_registro': no se puede verificar)."""
        path=self.path(analysis_id,'foto_resultado.json')
        original=json.loads(path.read_text(encoding='utf-8'))
        events=self.change_events(analysis_id)
        if events:
            status,broken=verify_chain(events)
            return {'events':events,'chain':status,'broken_at':broken}
        rebuilt=[{'type':'analisis','at':_analyzed_at(original,path),'by':'IA','data':{'count':original.get('count')}}]
        for r in self.reviews(analysis_id):
            rebuilt.append({'type':'revision','at':r.get('saved_at'),'by':r.get('reviewer') or (r.get('sample') or {}).get('responsible'),
                            'data':{k:r.get(k) for k in ('review_number','automatic_count','reviewed_count','added','removed','note')}})
        ufc=self._read_optional(analysis_id,'ufc.json')
        if ufc:
            rebuilt.append({'type':'ufc','at':ufc.get('saved_at'),'by':(ufc.get('sample') or {}).get('responsible'),
                            'data':{'reported':ufc['result'].get('reported'),'unit':ufc['result']['unit'],'exponent':ufc['exponent'],
                                    'volume_ml':ufc['volume_ml'],'count':ufc['count'],'in_range':ufc['result']['in_range']}})
        for i,e in enumerate(rebuilt,1):e['n']=i
        return {'events':rebuilt,'chain':'sin_registro','broken_at':None}

    # --- Revision de especialista (auditoria) ------------------------------------------------------------------

    def reviews(self,analysis_id):
        """Todas las revisiones, de la mas antigua a la mas reciente. Un analisis antiguo puede tener solo revision.json."""
        path=self.root/analysis_id/REVIEW_LOG
        if not path.is_file():
            legacy=self._read_optional(analysis_id,'revision.json')
            return [legacy] if legacy else []
        out=[]
        for line in path.read_text(encoding='utf-8').splitlines():
            try:out.append(json.loads(line))
            except ValueError:continue  # linea a medio escribir
        return out

    def versions(self,analysis_id):
        original=self._read(analysis_id,'foto_resultado.json')
        path=self.root/analysis_id/'ufc_versiones.json'
        saved=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        legacy=self._read_optional(analysis_id,'ufc.json')
        if legacy:saved.setdefault(str(legacy.get('review_number',0)),legacy)
        versions=[{'review_number':0,'count':original['count'],'centers':original.get('detections',[]),'ufc':saved.get('0')}]
        for i,review in enumerate(self.reviews(analysis_id),1):
            number=review.get('review_number',i)
            versions.append({**review,'review_number':number,'count':review['reviewed_count'],'ufc':saved.get(str(number))})
        return versions

    def save_review(self,analysis_id,review:Review):
        original=self._read(analysis_id,'foto_resultado.json')
        w=original['image_size']['width'];h=original['image_size']['height']
        if any(p.x>=w or p.y>=h for p in review.centers):raise ValueError('Centro fuera de imagen')
        with self._lock:
            number=len(self.reviews(analysis_id))+1
            record={'review_number':number,'saved_at':_now(),'reviewer':review.reviewer,'automatic_count':original['count'],
                    'reviewed_count':len(review.centers),'difference':len(review.centers)-original['count'],
                    **compare_centers(original.get('detections') or [],review.centers),
                    'centers':[p.model_dump() for p in review.centers],'note':review.note,
                    'review_type':'specialist_audit_not_model_prediction','affects_official_count':False}
            folder=self.root/analysis_id
            with open(folder/REVIEW_LOG,'a',encoding='utf-8') as log:log.write(json.dumps(record,ensure_ascii=False)+'\n')
            (folder/'revision.json').write_text(json.dumps(record,indent=2,ensure_ascii=False),encoding='utf-8')
            self._append_event(analysis_id,'revision',review.reviewer,
                               {k:record[k] for k in ('review_number','automatic_count','reviewed_count','difference','added','removed','note')})
        previous=self._read_optional(analysis_id,'ufc.json')
        if previous:
            self.save_ufc(analysis_id,PlateUfc(**{**previous,'review_number':number}))
        return record

    def _specialist_summary(self,analysis_id):
        reviews=self.reviews(analysis_id)
        if not reviews:return None
        last=reviews[-1]
        reviewer=last.get('reviewer') or (last.get('sample') or {}).get('responsible') or ''
        return {'reviewed_count':last['reviewed_count'],'difference':last['reviewed_count']-last['automatic_count'],
                'reviewer':reviewer,'saved_at':last.get('saved_at'),'reviews':len(reviews),
                'added':last.get('added'),'removed':last.get('removed')}

    # --- UFC ---------------------------------------------------------------------------------------------------

    def _save_sample(self,analysis_id,sample):
        (self.root/analysis_id/'muestra.json').write_text(sample.model_dump_json(indent=2),encoding='utf-8')

    def save_ufc(self,analysis_id,data:PlateUfc):
        """Calcula UFC con el conteo persistido de la versión seleccionada."""
        original=self._read(analysis_id,'foto_resultado.json')
        selected=next((v for v in self.versions(analysis_id) if v['review_number']==data.review_number),None)
        if selected is None:raise ValueError('Revisión no encontrada')
        count=selected['count']
        specialist=self._specialist_summary(analysis_id)
        dilution=Dilution(exponent=data.exponent,volume_ml=data.volume_ml,
                          plate_a=Plate(count=count,analysis_id=analysis_id),plate_b=Plate(count=data.duplicate_count))
        result=calcular_ufc(UfcInput(dilutions=[dilution],unit=data.unit,count_min=data.count_min,count_max=data.count_max))
        record={'analysis_id':analysis_id,'saved_at':_now(),
                'analyzed_at':_analyzed_at(original,self.path(analysis_id,'foto_resultado.json')),
                'count':count,'count_source':'revisado' if data.review_number else 'ia','automatic_count':original['count'],
                'specialist_count':specialist['reviewed_count'] if specialist else None,
                'specialist_difference':specialist['difference'] if specialist else None,
                'duplicate_source':'manual' if data.duplicate_count is not None else None,
                'integrity':self.integrity(analysis_id),**data.model_dump(),
                'formula':f'UFC/{data.unit} = promedio de colonias x 10^{data.exponent} / {data.volume_ml:g} mL','result':result}
        by=data.sample.responsible
        with self._lock:
            # Los datos de muestra se pueden cambiar, pero cada cambio queda registrado con su valor anterior.
            before=self._read_optional(analysis_id,'muestra.json')
            changes=sample_changes(before,data.sample.model_dump())
            if changes or before is None:
                self._append_event(analysis_id,'muestra',by,{'changes':changes,'initial':before is None})
            self._save_sample(analysis_id,data.sample)
            version_path=self.root/analysis_id/'ufc_versiones.json'
            versions=json.loads(version_path.read_text(encoding='utf-8')) if version_path.exists() else {}
            old=self._read_optional(analysis_id,'ufc.json')
            if old:versions.setdefault(str(old.get('review_number',0)),old)
            versions[str(data.review_number)]=record
            version_path.write_text(json.dumps(versions,ensure_ascii=False),encoding='utf-8')
            (self.root/analysis_id/'ufc.json').write_text(json.dumps(record,indent=2,ensure_ascii=False),encoding='utf-8')
            with open(self.root/HISTORY_LOG,'a',encoding='utf-8') as log:log.write(json.dumps(record,ensure_ascii=False)+'\n')
            self._append_event(analysis_id,'ufc',by,{'reported':result['reported'] if result else None,'unit':result['unit'] if result else None,
                               'exponent':data.exponent,'volume_ml':data.volume_ml,'count':count,'review_number':data.review_number,'duplicate_count':data.duplicate_count,
                               'in_range':result['in_range'] if result else None})
        return record

    # --- Historial ---------------------------------------------------------------------------------------------

    def history(self,limit=500):
        """Todos los analisis guardados, del mas reciente al mas antiguo, con su auditoria y su UFC si existen."""
        if not self.root.is_dir():return []
        out=[]
        for path in self.root.glob('*/foto_resultado.json'):
            ident=path.parent.name
            if not _valid_id(ident):continue
            try:
                original=self._read(ident,'foto_resultado.json')
                specialist=self._specialist_summary(ident)
                ufc=self._read_optional(ident,'ufc.json')
                summary=ufc and {'value':ufc['result']['value'],'reported':ufc['result'].get('reported'),
                                 'unit':ufc['result']['unit'],'in_range':ufc['result']['in_range'],'exponent':ufc['exponent'],
                                 'volume_ml':ufc['volume_ml'],'count':ufc['count'],'count_source':ufc['count_source'],
                                 'duplicate_count':ufc['duplicate_count'],'detection_limit':ufc['result'].get('detection_limit'),
                                 'log10':ufc['result'].get('log10'),'warnings':ufc['result']['warnings'],
                                 'sample':ufc['sample'],'saved_at':ufc['saved_at']}
                legacy_review=self._read_optional(ident,'revision.json') or {}
                sample=self._read_optional(ident,'muestra.json') or legacy_review.get('sample') or (ufc or {}).get('sample') or {}
                analyzed_at=_analyzed_at(original,path)
                integrity=self.integrity(ident)
                change_log=self.change_log_status(ident)
            except (OSError,ResultNotFound,ValueError,KeyError,TypeError):continue  # archivo borrado, corrupto o a medio escribir
            out.append({'analysis_id':ident,'analyzed_at':analyzed_at,'automatic_count':original.get('count'),
                        'reviewed_count':specialist['reviewed_count'] if specialist else None,'specialist':specialist,
                        'ufc':summary,'sample':sample,'integrity':integrity,'change_log':change_log})
        expanded=[]
        for item in out:
            for v in self.versions(item['analysis_id']):
                calculation=v.get('ufc')
                expanded.append({**item,'review_number':v['review_number'],
                    'reviewed_count':v['count'] if v['review_number'] else None,
                    'specialist':({'reviewed_count':v['count'],'difference':v['count']-item['automatic_count'],'reviewer':v.get('reviewer'),'reviews':v['review_number']} if v['review_number'] else None),
                    'ufc':({**calculation,**calculation['result']} if calculation else None)})
        out=expanded
        out.sort(key=lambda item:item['analyzed_at'],reverse=True)
        return out[:limit]

    def history_table(self):
        """Encabezados y filas del historial con sus tipos (numeros como numeros, fechas como fechas):
        la misma tabla sale como CSV o como Excel."""
        rows=[]
        for item in self.history(limit=100000):
            ufc=item['ufc'] or {}
            sample=item.get('sample') or ufc.get('sample') or {}
            specialist=item.get('specialist') or {}
            row={**item,**{k:v for k,v in ufc.items() if k!='sample'},**sample,
                 'specialist_count':specialist.get('reviewed_count'),'specialist_difference':specialist.get('difference'),
                 'specialist_reviews':specialist.get('reviews'),'reviewer':specialist.get('reviewer'),
                 'dilution':f"10^-{ufc['exponent']}" if ufc else '','warnings':' | '.join(ufc.get('warnings') or []),
                 'in_range':('si' if ufc.get('in_range') else 'no') if ufc else ''}
            rows.append([row.get(key) for _,key in CSV_COLUMNS])
        return [name for name,_ in CSV_COLUMNS],rows

    def history_csv(self):
        """Historial como CSV (UTF-8 con BOM para que Excel respete las tildes). Para abrir en Excel, mejor history_xlsx."""
        headers,rows=self.history_table()
        buffer=io.StringIO()
        writer=csv.writer(buffer)
        writer.writerow(headers)
        for row in rows:writer.writerow(['' if v is None else v for v in row])
        return '﻿'+buffer.getvalue()

    def history_xlsx(self):
        """Historial como libro de Excel: se abre con columnas, numeros y fechas en cualquier configuracion regional."""
        headers,rows=self.history_table()
        dates={i for i,(_,key) in enumerate(CSV_COLUMNS) if key in ('analyzed_at','saved_at')}
        def cell(i,value):
            if i in dates and isinstance(value,str):
                try:return datetime.fromisoformat(value)
                except ValueError:return value
            return value
        return build_xlsx(headers,[[cell(i,v) for i,v in enumerate(row)] for row in rows])
