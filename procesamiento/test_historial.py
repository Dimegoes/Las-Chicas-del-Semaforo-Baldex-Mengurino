"""Pruebas del calculo de UFC por placa y del historial (foto, conteo, revision y UFC guardados juntos)."""
import csv,io,json,os,re,tempfile,time,unittest,zipfile
from pathlib import Path
from PIL import Image
from fastapi.testclient import TestClient
from app.main import create_app
from app.schemas.samples import UfcInput
from app.schemas.results import Point
from app.services.results import CSV_COLUMNS,ResultStore,compare_centers
from app.services.ufc import calcular_ufc,redondear

def fake_analysis(root,ident,count,age=0,analyzed_at=None):
    """Crea la carpeta que dejaria /analyze: foto original y resultado del modelo."""
    folder=root/ident;folder.mkdir(parents=True)
    Image.new('RGB',(800,600),(40,40,40)).save(folder/'foto_original.jpg')
    result=folder/'foto_resultado.json'
    body={'count':count,'image_size':{'width':800,'height':600},'detections':[]}
    if analyzed_at:body['analyzed_at']=analyzed_at
    result.write_text(json.dumps(body),encoding='utf-8')
    if age:os.utime(result,(time.time()-age,time.time()-age))
    return ident

A,B,C='a'*32,'b'*32,'c'*32

class ReportTests(unittest.TestCase):
    def test_two_significant_figures_and_log(self):
        self.assertEqual(redondear(46500),47000);self.assertEqual(redondear(1234.5),1200);self.assertEqual(redondear(0),0)
        r=calcular_ufc(UfcInput(dilutions=[{'exponent':2,'volume_ml':.1,'plate_a':{'count':45},'plate_b':{'count':48}}]))
        self.assertEqual(r['reported'],47000);self.assertAlmostEqual(r['log10'],4.67)
        self.assertEqual(r['rows'][0]['counts'],[45,48])

class HistoryApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.api=self.root/'api'
    def tearDown(self):self.tmp.cleanup()
    def client(self,key=None):
        return TestClient(create_app(output=self.api,samples_db=self.root/'m.db',use_hybrid=False,access_key=key))

    def test_ufc_uses_automatic_count_and_is_saved_next_to_photo(self):
        fake_analysis(self.api,A,45)
        with self.client() as c:
            body={'exponent':2,'volume_ml':.1,'duplicate_count':48,'sample':{'code':'M-001','sample_type':'Suelo','responsible':'Ana'}}
            r=c.post(f'/results/{A}/ufc',json=body);self.assertEqual(r.status_code,200,r.text)
            rec=r.json()
            self.assertEqual((rec['count'],rec['count_source'],rec['automatic_count'],rec['specialist_count']),(45,'ia',45,None))
            self.assertAlmostEqual(rec['result']['value'],46500);self.assertEqual(rec['result']['unit'],'UFC/mL')
            self.assertTrue(rec['result']['in_range']);self.assertEqual(rec['result']['warnings'],[])
            saved=c.get(f'/results/{A}/ufc.json').json()
            self.assertEqual(saved['sample']['code'],'M-001');self.assertEqual(saved['result']['reported'],47000)
        log=(self.api/'historial.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(log),1);self.assertEqual(json.loads(log[0])['analysis_id'],A)

    def test_specialist_review_is_audit_and_never_changes_ufc(self):
        fake_analysis(self.api,A,40)
        with self.client() as c:
            centers=[{'x':10+i,'y':10} for i in range(120)]
            r=c.post(f'/results/{A}/review',json={'reviewer':'Dra. Ana','centers':centers,'note':'faltaban colonias pequenas'})
            self.assertEqual(r.status_code,200,r.text)
            rec=r.json()
            self.assertEqual((rec['review_number'],rec['automatic_count'],rec['reviewed_count'],rec['difference']),(1,40,120,80))
            self.assertFalse(rec['affects_official_count'])
            first=c.post(f'/results/{A}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':3,'volume_ml':1,'unit':'g'}).json()
            self.assertEqual((first['count'],first['count_source'],first['specialist_count'],first['specialist_difference']),(40,'ia',120,80))
            self.assertAlmostEqual(first['result']['value'],40000);self.assertEqual(first['result']['unit'],'UFC/g')
            self.assertTrue(any('una sola placa' in w for w in first['result']['warnings']))
            c.post(f'/results/{A}/review',json={'reviewer':'Ing. Luis','centers':centers[:41]})
            c.post(f'/results/{A}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':2,'volume_ml':1,'unit':'g'})
            saved=c.get(f'/results/{A}/ufc.json').json()
            self.assertEqual((saved['exponent'],saved['count'],saved['specialist_count']),(2,40,41))
            item=next(i for i in c.get('/history').json() if i['review_number']==2)
            self.assertEqual((item['specialist']['reviews'],item['specialist']['reviewer'],item['specialist']['difference']),(2,'Ing. Luis',1))
            self.assertEqual(c.get(f'/results/{A}/revision.json').json()['review_number'],2)
        lines=(self.api/A/'revisiones.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual([json.loads(l)['reviewer'] for l in lines],['Dra. Ana','Ing. Luis'])
        self.assertEqual(len((self.api/'historial.jsonl').read_text(encoding='utf-8').splitlines()),3)

    def test_versions_keep_counts_marks_and_ufc_separate(self):
        fake_analysis(self.api,A,40)
        with self.client() as c:
            body={'sample':{'code':'M','sample_type':'Agua'},'exponent':1,'volume_ml':.1}
            c.post(f'/results/{A}/ufc',json=body).raise_for_status()
            for n in [80,75]:
                marks=[{'x':i+1,'y':10,'r':5,'kind':'manual'} for i in range(n)]
                c.post(f'/results/{A}/review',json={'reviewer':'Ana','centers':marks}).raise_for_status()
            versions=c.get(f'/results/{A}/versiones').json()
            self.assertEqual([v['count'] for v in versions],[40,80,75])
            self.assertEqual([v['ufc']['result']['value'] for v in versions],[4000,8000,7500])
            self.assertEqual(len(versions[1]['centers']),80)
            self.assertEqual(versions[1]['centers'][0]['r'],5)
            rec=c.post(f'/results/{A}/ufc',json={**body,'review_number':1,'exponent':2}).json()
            self.assertEqual((rec['count'],rec['automatic_count'],rec['result']['value']),(80,40,80000))
            self.assertEqual(c.post(f'/results/{A}/ufc',json={**body,'review_number':99}).status_code,400)
            items=c.get('/history').json()
            self.assertEqual([i['review_number'] for i in items],[0,1,2])
            self.assertEqual([i['ufc']['value'] for i in items],[4000,80000,7500])

    def test_review_compares_against_ai_detections(self):
        detections=[{'x':10.5,'y':10.5},{'x':20,'y':20},{'x':30,'y':30}]
        centers=[Point(x=10.5,y=10.5),Point(x=30.4,y=30),Point(x=50,y=50)]
        self.assertEqual(compare_centers(detections,centers),{'matched':2,'added':1,'removed':1})

    def test_integrity_seal_detects_later_edits(self):
        fake_analysis(self.api,A,10);fake_analysis(self.api,B,20)
        store=ResultStore(self.api);store.seal(A)
        self.assertEqual((store.integrity(A),store.integrity(B)),('ok','sin_sello'))
        result=self.api/A/'foto_resultado.json'
        result.write_text(result.read_text(encoding='utf-8').replace('"count": 10','"count": 99'),encoding='utf-8')
        os.utime(result,(time.time()+5,time.time()+5))
        self.assertEqual(store.integrity(A),'modificado')
        with self.client() as c:
            row=[r for r in csv.DictReader(io.StringIO(c.get('/history/csv').content.decode('utf-8-sig'))) if r['id_analisis']==A][0]
            self.assertEqual((row['colonias_ia'],row['integridad']),('99','modificado'))

    def test_specialist_key_protects_reviews(self):
        fake_analysis(self.api,A,3)
        app=create_app(output=self.api,samples_db=self.root/'m.db',use_hybrid=False,access_key='k',specialist_key='esp')
        with TestClient(app) as c:
            h={'X-Clave':'k'}
            self.assertTrue(c.get('/health',headers=h).json()['specialist_key_required'])
            self.assertEqual(c.get('/specialist',headers=h).status_code,403)
            self.assertEqual(c.get('/api/specialist',headers={**h,'X-Clave-Especialista':'esp'}).status_code,200)
            body={'reviewer':'Ana','centers':[]}
            self.assertEqual(c.post(f'/results/{A}/review',json=body,headers=h).status_code,403)
            self.assertEqual(c.post(f'/results/{A}/review',json=body,headers={**h,'X-Clave-Especialista':'otra'}).status_code,403)
            self.assertEqual(c.post(f'/results/{A}/review',json=body,headers={**h,'X-Clave-Especialista':'esp'}).status_code,200)
            self.assertEqual(c.post(f'/results/{A}/review',json=body,headers={'X-Clave-Especialista':'esp'}).status_code,401)

    def test_out_of_range_and_zero_counts_warn(self):
        fake_analysis(self.api,A,12);fake_analysis(self.api,B,0)
        with self.client() as c:
            low=c.post(f'/results/{A}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':1,'volume_ml':.1}).json()['result']
            self.assertFalse(low['in_range']);self.assertTrue(any('estimacion' in w for w in low['warnings']))
            zero=c.post(f'/results/{B}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':1,'volume_ml':.1}).json()['result']
            self.assertEqual(zero['value'],0);self.assertAlmostEqual(zero['detection_limit'],100)

    def test_history_newest_first_with_and_without_ufc(self):
        fake_analysis(self.api,A,45,age=300);fake_analysis(self.api,B,80,age=100);fake_analysis(self.api,C,10)
        (self.api/'nota.txt').write_text('no es un analisis',encoding='utf-8')
        (self.api/('d'*32)).mkdir()  # carpeta sin resultado: se ignora
        with self.client() as c:
            c.post(f'/results/{B}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':1,'volume_ml':.1,'sample':{'code':'M-002','sample_type':'Agua'}})
            items=c.get('/history').json()
            self.assertEqual([i['analysis_id'] for i in items],[C,B,A])
            self.assertIsNone(items[0]['ufc'])
            self.assertEqual(items[1]['ufc']['sample']['code'],'M-002');self.assertAlmostEqual(items[1]['ufc']['value'],8000)
            self.assertEqual(len(c.get('/history?limit=1').json()),1)
            text=c.get('/history/csv').content.decode('utf-8-sig')
            rows=list(csv.DictReader(io.StringIO(text)))
            self.assertEqual(len(rows),3)
            self.assertEqual((rows[1]['codigo_muestra'],rows[1]['dilucion'],rows[1]['en_rango_contable']),('M-002','10^-1','si'))
            self.assertEqual(rows[0]['ufc'],'')

    def test_date_saved_in_result_wins_over_file_date(self):
        # Copiar o restaurar la carpeta cambia la fecha de los archivos; la fecha del JSON no cambia.
        fake_analysis(self.api,A,10,analyzed_at='2026-01-05T09:00:00')
        fake_analysis(self.api,B,20,age=3600)
        with self.client() as c:
            items=c.get('/history').json()
            self.assertEqual([i['analysis_id'] for i in items],[B,A])
            self.assertEqual(items[1]['analyzed_at'],'2026-01-05T09:00:00')
            self.assertEqual(c.post(f'/results/{A}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':1,'volume_ml':.1}).json()['analyzed_at'],'2026-01-05T09:00:00')

    def test_thumbnail_is_small_and_cached(self):
        fake_analysis(self.api,A,5)
        with self.client() as c:
            r=c.get(f'/results/{A}/miniatura.jpg');self.assertEqual(r.status_code,200)
            with Image.open(io.BytesIO(r.content)) as im:self.assertLessEqual(max(im.size),360)
        self.assertTrue((self.api/A/'miniatura.jpg').is_file())

    def test_errors_and_access_key(self):
        fake_analysis(self.api,A,45)
        with self.client(key='k') as c:
            self.assertEqual(c.get('/api/history').status_code,401)
            self.assertEqual(c.get('/api/history/csv?clave=k').status_code,200)
            h={'X-Clave':'k'}
            self.assertEqual(c.post(f'/results/{B}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':1,'volume_ml':.1},headers=h).status_code,404)
            self.assertEqual(c.post('/results/xyz/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':1,'volume_ml':.1},headers=h).status_code,404)
            self.assertEqual(c.post(f'/results/{A}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':1,'volume_ml':0},headers=h).status_code,422)
            self.assertEqual(c.post(f'/results/{A}/ufc',json={'sample':{'code':'M-TEST','sample_type':'Agua','responsible':'Ana'},'exponent':1,'volume_ml':.1,'count_min':300,'count_max':30},headers=h).status_code,422)
            self.assertEqual(c.get(f'/results/{A}/historial.jsonl',headers=h).status_code,404)


    def test_required_fields_and_review_csv_without_ufc(self):
        fake_analysis(self.api,A,12)
        with self.client() as c:
            for sample in (None, {}, {'code':'  ','sample_type':'Agua'}, {'code':'X','sample_type':' '}):
                body={'exponent':1,'volume_ml':1}
                if sample is not None:body['sample']=sample
                self.assertEqual(c.post(f'/results/{A}/ufc',json=body).status_code,422)
            for reviewer in (None,'','   '):
                body={'centers':[]}
                if reviewer is not None:body['reviewer']=reviewer
                self.assertEqual(c.post(f'/results/{A}/review',json=body).status_code,422)
            r=c.post(f'/results/{A}/review',json={'centers':[{'x':10,'y':10}],'reviewer':' Valeria '})
            self.assertEqual(r.status_code,200,r.text)
            row=list(csv.DictReader(io.StringIO(c.get('/history/csv').content.decode('utf-8-sig'))))[1]
            self.assertEqual((row['colonias_ia'],row['colonias_especialista'],row['diferencia_especialista'],row['revisado_por']),('12','1','-11','Valeria'))
            self.assertEqual((row['codigo_muestra'],row['ufc']),('',''))
            self.assertNotIn('advertencias',row)
            sample={'code':' M-01 ','sample_type':'Agua de riego','responsible':'Valeria','notes':'Primera, prueba'}
            c.post(f'/results/{A}/ufc',json={'exponent':1,'volume_ml':1,'duplicate_count':15,'sample':sample})
            row=list(csv.DictReader(io.StringIO(c.get('/history/csv').content.decode('utf-8-sig'))))[0]
            self.assertEqual((row['codigo_muestra'],row['tipo_muestra'],row['responsable'],row['observaciones']),('M-01','Agua de riego','Valeria','Primera, prueba'))
            self.assertEqual((row['colonias_usadas_ufc'],row['origen_conteo_ufc'],row['placa_duplicada_manual']),('12','ia','15'))
            sample['code']='M-02';sample['notes']='Nueva observación'
            c.post(f'/results/{A}/ufc',json={'exponent':1,'volume_ml':1,'sample':sample})
            row=list(csv.DictReader(io.StringIO(c.get('/history/csv').content.decode('utf-8-sig'))))[0]
            self.assertEqual((row['codigo_muestra'],row['observaciones']),('M-02','Nueva observación'))

    def test_review_preserves_radius_and_kind(self):
        fake_analysis(self.api,A,12)
        with self.client() as c:
            point={'x':50,'y':60,'r':23.5,'kind':'manual'}
            body={'centers':[point],'reviewer':'Ana'}
            response=c.post(f'/results/{A}/review',json=body)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(c.get(f'/results/{A}/revision.json').json()['centers'],[point])
            body['centers'][0]['r']=-1
            self.assertEqual(c.post(f'/results/{A}/review',json=body).status_code,422)

    def test_change_log_keeps_every_change_and_detects_tampering(self):
        fake_analysis(self.api,A,10);ResultStore(self.api).seal(A)
        with self.client() as c:
            first={'code':'M-1','sample_type':'Agua','responsible':'Ana','notes':'a'}
            c.post(f'/results/{A}/ufc',json={'exponent':1,'volume_ml':1,'sample':first})
            c.post(f'/results/{A}/ufc',json={'exponent':2,'volume_ml':1,'sample':first})  # misma muestra: no hay cambio de muestra
            c.post(f'/results/{A}/ufc',json={'exponent':2,'volume_ml':1,'sample':{**first,'code':'M-2','responsible':'Rosa'}})
            c.post(f'/results/{A}/review',json={'reviewer':'Luis','centers':[{'x':5,'y':5}],'note':'falta una'})
            log=c.get(f'/results/{A}/cambios').json()
            self.assertEqual(log['chain'],'ok')
            events=log['events']
            self.assertEqual([e['type'] for e in events],['analisis','muestra','ufc','ufc','muestra','ufc','revision','ufc'])
            self.assertEqual([e['by'] for e in events],['IA','Ana','Ana','Ana','Rosa','Rosa','Luis','Rosa'])
            self.assertTrue(events[1]['data']['initial'])
            self.assertEqual(events[4]['data'],{'changes':{'code':['M-1','M-2']},'initial':False})
            self.assertEqual((events[6]['data']['reviewed_count'],events[6]['data']['note']),(1,'falta una'))
            self.assertEqual(c.get('/history').json()[0]['change_log'],'ok')
            path=self.api/A/'cambios.jsonl';lines=path.read_text(encoding='utf-8').splitlines()
            path.write_text('\n'.join([lines[0],lines[1].replace('M-1','M-9'),*lines[2:]])+'\n',encoding='utf-8')
            self.assertEqual((c.get(f'/results/{A}/cambios').json()['chain'],c.get(f'/results/{A}/cambios').json()['broken_at']),('roto',2))
            path.write_text('\n'.join([*lines[:2],*lines[3:]])+'\n',encoding='utf-8')  # borrar una linea tambien rompe la cadena
            self.assertEqual(c.get(f'/results/{A}/cambios').json()['broken_at'],3)
            row=list(csv.DictReader(io.StringIO(c.get('/history/csv').content.decode('utf-8-sig'))))[0]
            self.assertEqual(row['registro_cambios'],'roto')

    def test_older_plate_change_log_is_rebuilt_without_verification(self):
        fake_analysis(self.api,A,7,analyzed_at='2026-11-01T10:00:00')
        (self.api/A/'revision.json').write_text(json.dumps({'automatic_count':7,'reviewed_count':8,'sample':{'responsible':'Ana'}}),encoding='utf-8')
        with self.client() as c:
            log=c.get(f'/results/{A}/cambios').json()
            self.assertEqual((log['chain'],[e['type'] for e in log['events']]),('sin_registro',['analisis','revision']))
            self.assertEqual((log['events'][0]['at'],log['events'][1]['by']),('2026-11-01T10:00:00','Ana'))
            self.assertEqual(c.get(f'/results/{B}/cambios').status_code,404)

    def test_excel_export_has_real_cells_numbers_and_dates(self):
        fake_analysis(self.api,A,45,analyzed_at='2026-11-30T14:39:50')
        with self.client() as c:
            sample={'code':'=CMD()','sample_type':'Agua de riego','responsible':'Valeria','notes':'Señal, con coma'}
            c.post(f'/results/{A}/ufc',json={'exponent':2,'volume_ml':.1,'sample':sample})
            r=c.get('/history/xlsx')
            self.assertEqual(r.status_code,200)
            self.assertIn('spreadsheetml',r.headers['content-type'])
            self.assertIn('historial_ufc.xlsx',r.headers['content-disposition'])
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            self.assertIsNone(z.testzip())
            sheet=z.read('xl/worksheets/sheet1.xml').decode('utf-8')
        cols=[name for name,_ in CSV_COLUMNS]
        ref=lambda name,row:f'{chr(65+cols.index(name)) if cols.index(name)<26 else "A"+chr(65+cols.index(name)-26)}{row}'
        cell=lambda name,row:re.search(rf'<c r="{ref(name,row)}"[^>]*>(.*?)</c>',sheet).group(0)
        self.assertIn('<t>fecha_analisis</t>',cell('fecha_analisis',1))
        self.assertIn('s="2"',cell('fecha_analisis',2))  # fecha real con formato dd/mm/yyyy hh:mm
        self.assertIn('<v>45</v>',cell('colonias_ia',2))  # numero, no texto
        self.assertIn('<v>45000.0</v>',cell('ufc',2))
        self.assertIn('t="inlineStr"',cell('codigo_muestra',2))  # "=CMD()" queda como texto, nunca como formula
        self.assertIn('Señal, con coma',cell('observaciones',2))
        self.assertIn('<autoFilter',sheet);self.assertIn('state="frozen"',sheet)

    def test_same_interface_localhost_and_network(self):
        for host in ('localhost','192.168.1.10'):
            with TestClient(create_app(output=self.api,samples_db=self.root/'m.db',use_hybrid=False),base_url=f'http://{host}') as c:
                page=c.get('/')
                self.assertEqual(page.status_code,200)
                self.assertIn('ÑawIA',page.text)
                self.assertEqual(page.headers['cache-control'],'no-cache')
                self.assertEqual(c.get('/api/history').status_code,200)

if __name__=='__main__':unittest.main(verbosity=2)
