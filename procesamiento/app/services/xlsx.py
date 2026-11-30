"""Libro de Excel (.xlsx) minimo, sin dependencias: una hoja con encabezado, filtros y fechas reales.

Un CSV depende de la configuracion regional: en Windows es-PE el separador de lista es ';' y Excel no separa las
columnas de un CSV con comas. Un .xlsx guarda celdas, numeros y fechas, y se abre igual en cualquier region.
Los textos van como cadenas en linea (inlineStr): un valor que empiece con '=' nunca se interpreta como formula."""
from datetime import datetime
from xml.sax.saxutils import escape
import io,re,zipfile

_INVALID_XML=re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]')
_EPOCH=datetime(1899,12,30)  # fecha cero de Excel (sistema 1900)

def _col(n):
    """0 -> A, 25 -> Z, 26 -> AA."""
    name=''
    n+=1
    while n:n,r=divmod(n-1,26);name=chr(65+r)+name
    return name

def _text(value):return escape(_INVALID_XML.sub('',str(value)),{'"':'&quot;'})

def _cell(ref,value,header=False):
    if value is None or value=='':return ''
    if header:return f'<c r="{ref}" s="1" t="inlineStr"><is><t>{_text(value)}</t></is></c>'
    if isinstance(value,bool):return f'<c r="{ref}" t="inlineStr"><is><t>{"si" if value else "no"}</t></is></c>'
    if isinstance(value,datetime):
        serial=(value-_EPOCH).total_seconds()/86400
        return f'<c r="{ref}" s="2"><v>{serial:.8f}</v></c>'
    if isinstance(value,(int,float)):return f'<c r="{ref}"><v>{value!r}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{_text(value)}</t></is></c>'

def _width(values):
    longest=max((len(v.strftime('%d/%m/%Y %H:%M')) if isinstance(v,datetime) else len(str(v)) for v in values if v not in (None,'')),default=8)
    return min(max(longest+2,10),60)

def build_xlsx(headers,rows,sheet='Historial'):
    """headers: lista de nombres; rows: listas de valores (str, int, float, datetime o None). Devuelve los bytes del .xlsx."""
    last=_col(len(headers)-1)
    widths=''.join(f'<col min="{i+1}" max="{i+1}" width="{_width([h,*(r[i] for r in rows)])}" customWidth="1"/>' for i,h in enumerate(headers))
    lines=[f'<row r="1">{"".join(_cell(f"{_col(i)}1",h,True) for i,h in enumerate(headers))}</row>']
    for n,row in enumerate(rows,2):
        lines.append(f'<row r="{n}">{"".join(_cell(f"{_col(i)}{n}",v) for i,v in enumerate(row))}</row>')
    sheet_xml=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        f'<cols>{widths}</cols><sheetData>{"".join(lines)}</sheetData>'
        f'<autoFilter ref="A1:{last}{max(len(rows)+1,1)}"/></worksheet>')
    styles=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="dd/mm/yyyy hh:mm"/></numFmts>'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF123E28"/><bgColor indexed="64"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    workbook=('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{_text(sheet)}" sheetId="1" r:id="rId1"/></sheets>'
        f'<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">{_text(sheet)}!$A$1:${last}${max(len(rows)+1,1)}</definedName></definedNames>'
        '</workbook>')
    parts={
        '[Content_Types].xml':'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>',
        '_rels/.rels':'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>',
        'xl/_rels/workbook.xml.rels':'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>',
        'xl/workbook.xml':workbook,'xl/styles.xml':styles,'xl/worksheets/sheet1.xml':sheet_xml}
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
        for name,content in parts.items():z.writestr(name,content)
    return buffer.getvalue()
