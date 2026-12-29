#!/usr/bin/env python3
"""Spreadsheets: what `desk` reads and writes against openpyxl, xlwt, xlrd, pandas and LibreOffice.

    tests/tables/sheets.py path/to/desk [name of a test]

Programs that are not installed are left out with a message. Files that no program writes are put together by hand here.
"""
import datetime as dt
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

DESK = os.path.abspath(sys.argv[1])
ONLY = sys.argv[2] if len(sys.argv) > 2 else ''
DIR = tempfile.mkdtemp(prefix='sheets')
bad = 0


def have(name):
    try:
        return __import__(name)
    except ImportError:
        print('skip: %s is not installed' % name)


openpyxl, xlwt, xlrd, pandas = have('openpyxl'), have('xlwt'), have('xlrd'), have('pandas')
office = shutil.which('libreoffice') or print('skip: LibreOffice is not installed')


def path(name):
    return os.path.join(DIR, name)


def desk(*a):
    r = subprocess.run([DESK] + list(a), capture_output=True, timeout=60)
    if r.returncode not in (0, 1):
        return 'CRASH %d %s' % (r.returncode, r.stderr.decode(errors='replace')[:300])
    if r.returncode:
        return 'ERROR ' + r.stderr.decode().strip()
    return r.stdout.decode()


def rows(f, *a):
    t = desk('dump', path(f), *a)
    return t.strip() if t.startswith(('CRASH', 'ERROR')) else [json.loads(x) for x in t.splitlines()]


def types(f, *a):
    """[(sheet, rows, [(column, type)])]"""
    t, v = desk('sheets', path(f), *a), []
    if t.startswith(('CRASH', 'ERROR')):
        return t.strip()
    for x in t.splitlines():
        if x.startswith('  '):
            i = x.index('" ', 3) + 1 if x[2] == '"' else x.index(' ', 2)
            v[-1][2].append((x[2:i].strip('"').replace('""', '"'), x[i + 1:]))
        else:
            v.append((x[:x.rindex(' ')], x[x.rindex(' ') + 1:], []))
    return v


def same(what, got, want):
    global bad
    if got == want:
        print('ok', what)
        return
    bad += 1
    print('FAIL', what)
    if isinstance(got, list) and isinstance(want, list) and len(got) == len(want):
        for a, b in zip(got, want):
            if a != b:
                got, want = a, b
                break
    print('    got  %s\n    want %s' % (str(got)[:600], str(want)[:600]))


def has(what, got, part):
    same(what, part if part in str(got) else got, part)


# ---- Files by hand

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'


def xlsx(name, sheet, strings='', styles='', book='', sheets=None, prefix='xl/', files=None, pack=zipfile.ZIP_DEFLATED):
    sheets = sheets or [('S', '')]
    with zipfile.ZipFile(path(name), 'w', pack) as z:
        z.writestr('_rels/.rels', '<Relationships><Relationship Id="a" Type="%s/officeDocument" Target="/%sworkbook.xml"/></Relationships>' % (REL, prefix))
        z.writestr(prefix + 'workbook.xml', '<?xml version="1.0"?><workbook %s>%s<sheets>%s</sheets></workbook>' % (NS, book, ''.join('<sheet name="%s" sheetId="%d" %s r:id="rId%d"/>' % (n, i + 1, x, i + 1) for i, (n, x) in enumerate(sheets))))
        z.writestr(prefix + '_rels/workbook.xml.rels', '<Relationships>%s<Relationship Id="s" Type="%s/sharedStrings" Target="sharedStrings.xml"/><Relationship Id="t" Type="%s/styles" Target="./styles.xml"/></Relationships>' % (''.join('<Relationship Id="rId%d" Type="%s/worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, REL, i + 1) for i in range(len(sheets))), REL, REL))
        for i in range(len(sheets)):
            t = sheet if isinstance(sheet, (str, bytes)) else sheet[i]
            z.writestr(prefix + 'worksheets/sheet%d.xml' % (i + 1), t if isinstance(t, bytes) or t.startswith('<?') else '<worksheet %s><sheetData>%s</sheetData></worksheet>' % (NS, t))
        if strings:
            z.writestr(prefix + 'sharedStrings.xml', '<sst %s>%s</sst>' % (NS, strings))
        if styles:
            z.writestr(prefix + 'styles.xml', '<styleSheet %s>%s</styleSheet>' % (NS, styles))
        for n, d in (files or {}).items():
            z.writestr(n, d)


ODS = ' '.join('xmlns:%s="urn:oasis:names:tc:opendocument:xmlns:%s:1.0"' % (x, x) for x in ('office', 'table', 'text', 'manifest')) + ' xmlns:calcext="urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0"'


def ods(name, tables, files=None):
    with zipfile.ZipFile(path(name), 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('mimetype', 'application/vnd.oasis.opendocument.spreadsheet', zipfile.ZIP_STORED)
        z.writestr('content.xml', '<?xml version="1.0" encoding="UTF-8"?><office:document-content %s><office:body><office:spreadsheet>%s</office:spreadsheet></office:body></office:document-content>' % (ODS, tables))
        for n, d in (files or {}).items():
            z.writestr(n, d)


def s(ref, text):
    return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, text)


def n(ref, value, style=''):
    return '<c r="%s"%s><v>%s</v></c>' % (ref, ' s="%s"' % style if style else '', value)


# ---- Tests

NOW = dt.datetime(2024, 2, 29, 13, 30, 5)
DATA = [
    ['id', 'name', 'price', 'when', 'day', 'at', 'ok', 'mixed'],
    [1, 'Zoë <&> "q"', 1.5, NOW, dt.date(2024, 2, 29), dt.time(1, 2, 3), True, 'x'],
    [2, None, 2, NOW + dt.timedelta(milliseconds=250), dt.date(1999, 12, 31), dt.time(23, 59, 59), False, 7],
    [3, ' two\nlines ', None, None, None, None, None, 2.5],
]
DATA_TYPES = [('id', 'BIGINT'), ('name', 'VARCHAR'), ('price', 'DOUBLE'), ('when', 'TIMESTAMP'), ('day', 'DATE'), ('at', 'TIME'), ('ok', 'BOOLEAN'), ('mixed', 'VARCHAR')]
DATA_ROWS = [
    ['1', 'Zoë <&> "q"', '1.5', '2024-02-29 13:30:05', '2024-02-29', '01:02:03', 'true', 'x'],
    ['2', None, '2.0', '2024-02-29 13:30:05.25', '1999-12-31', '23:59:59', 'false', '7'],
    ['3', ' two\nlines ', None, None, None, None, None, '2.5'],
]


def make_data():
    b = openpyxl.Workbook()
    w = b.active
    w.title = 'Data'
    for r in DATA:
        w.append(r)
    w = b.create_sheet('Second & last')
    w['C4'], w['D4'], w['C5'], w['D5'] = 'k', 'v', 'a', 1
    b['Second & last'].sheet_state = 'hidden'
    b.save(path('data.xlsx'))


def test_openpyxl():
    if not openpyxl:
        return
    make_data()
    same('openpyxl: sheets and types', types('data.xlsx'), [('Data', '3', DATA_TYPES), ('Second & last', '1', [('k', 'VARCHAR'), ('v', 'BIGINT')])])
    same('openpyxl: rows', rows('data.xlsx'), DATA_ROWS)
    same('openpyxl: a hidden sheet that begins further down', rows('data.xlsx', 'sheet=Second & last'), [['a', '1']])
    b = openpyxl.Workbook()
    b.epoch = openpyxl.utils.datetime.CALENDAR_MAC_1904
    w = b.active
    for r in [['d', 't'], [dt.date(2024, 2, 29), NOW], [dt.date(1904, 1, 2), NOW]]:
        w.append(r)
    b.save(path('mac.xlsx'))
    same('openpyxl: days since 1904', rows('mac.xlsx'), [['2024-02-29', '2024-02-29 13:30:05'], ['1904-01-02', '2024-02-29 13:30:05']])
    b = openpyxl.Workbook()
    w = b.active
    w.append(['length', 'short'])
    for x in (dt.timedelta(hours=30, minutes=5), dt.timedelta(minutes=7)):
        w.append([x, dt.timedelta(minutes=3)])
    b.save(path('length.xlsx'))
    same('openpyxl: lengths of time', (types('length.xlsx')[0][2], rows('length.xlsx')), ([('length', 'INTERVAL'), ('short', 'INTERVAL')], [['30:05:00', '00:03:00'], ['00:07:00', '00:03:00']]))


def back(f):
    """What openpyxl reads from a file, in the way of DATA."""
    b = openpyxl.load_workbook(path(f))
    return [[c.date() if isinstance(c, dt.datetime) and j == 4 else c for j, c in enumerate(r)] for r in b.worksheets[0].iter_rows(values_only=True)]


def test_round():
    if not openpyxl:
        return
    make_data()
    for f in ('xlsx', 'xls', 'ods'):
        t = desk('convert', path('data.xlsx'), path('round.' + f))
        same('%s: written' % f, t, '')
        same('%s: types come back' % f, types('round.' + f), types('data.xlsx'))
        same('%s: rows come back' % f, (rows('round.' + f), rows('round.' + f, 'sheet=Second & last')), (DATA_ROWS, [['a', '1']]))
    # A column of all kinds has become one of texts.
    data = [[str(c) if j == 7 else c for j, c in enumerate(r)] for r in DATA]
    same('xlsx: openpyxl reads the same', back('round.xlsx'), data)
    b = openpyxl.load_workbook(path('round.xlsx'))
    w = b.worksheets[0]
    same('xlsx: header and formats', (b.sheetnames, w.freeze_panes, w['A1'].font.b, w['A2'].font.b, w['E2'].number_format.replace('\\', '')), (['Data', 'Second & last'], 'A2', True, False, 'yyyy-mm-dd'))
    if xlrd:
        b = xlrd.open_workbook(path('round.xls'), formatting_info=True)
        w = b.sheet_by_index(0)
        got = []
        for i in range(w.nrows):
            r = []
            for c in w.row(i):
                v = c.value
                if c.ctype == 3:
                    v = xlrd.xldate_as_datetime(v, 0) if v >= 1 else (dt.datetime(2000, 1, 1) + dt.timedelta(seconds=round(v * 86400))).time()
                r.append(None if c.ctype in (0, 6) else bool(v) if c.ctype == 4 else v)
            got.append(r)
        for r in got[1:]:
            r[4] = r[4] and r[4].date()
        same('xls: xlrd reads the same', (b.sheet_names(), got), (['Data', 'Second & last'], data))
    if pandas:
        p = pandas.read_excel(path('round.xlsx'))
        same('xlsx: pandas reads the same', [str(x) for x in p.dtypes][:4] + [str(p.when[1])], ['int64', str(p.name.dtype), 'float64', str(p.when.dtype), '2024-02-29 13:30:05.250000'])
    z = zipfile.ZipFile(path('round.ods'))
    e = z.infolist()[0]
    same('ods: the kind of file comes first and is not packed', (e.filename, e.compress_type, open(path('round.ods'), 'rb').read()[30:84]), ('mimetype', 0, b'mimetypeapplication/vnd.oasis.opendocument.spreadsheet'))
    same('zip: Python finds nothing wrong', [zipfile.ZipFile(path('round.' + f)).testzip() for f in ('xlsx', 'ods')], [None, None])


def soffice(to, *files):
    os.makedirs(path('out'), exist_ok=True)
    subprocess.run([office, '-env:UserInstallation=file://' + path('profile'), '--headless', '--convert-to', to, '--outdir', path('out')] + [path(f) for f in files], capture_output=True, timeout=110)


def test_office():
    if not office or not openpyxl:
        return
    make_data()
    for f in ('xlsx', 'xls', 'ods'):
        desk('convert', path('data.xlsx'), path('mine_%s.%s' % (f, f)))
    soffice('csv', 'data.xlsx', 'mine_xlsx.xlsx', 'mine_xls.xls', 'mine_ods.ods')
    get = lambda f: open(path('out/' + f), encoding='utf-8').read() if os.path.exists(path('out/' + f)) else 'not converted'
    want = 'id,name,price,when,day,at,ok,mixed\n1,"Zoë <&> ""q""",1.5,2024-02-29 13:30:05,2024-02-29,01:02:03,TRUE,x\n2,,2,2024-02-29 13:30:05.250,1999-12-31,23:59:59,FALSE,7\n3," two\nlines ",,,,,,2.5\n'
    for f in ('xlsx', 'xls', 'ods'):
        t = get('mine_%s.csv' % f)
        for a, b in [('01:02:03 AM', '01:02:03'), ('1:02:03 AM', '01:02:03'), ('11:59:59 PM', '23:59:59')]:
            t = t.replace(a, b)
        same('%s: LibreOffice reads the same' % f, t, want.replace('TRUE', '1').replace('FALSE', '0') if f == 'xls' and ',1,x' in t else want)
    soffice('xls:MS Excel 97', 'data.xlsx')
    soffice('ods', 'data.xlsx')
    soffice('xlsx', 'mine_ods.ods')
    want = types('data.xlsx')
    for f in ('data.xls', 'data.ods', 'mine_ods.xlsx'):
        same('%s from LibreOffice' % f, (types('out/' + f), rows('out/' + f)), (want, DATA_ROWS))


def test_xlwt():
    if not xlwt:
        return
    b = xlwt.Workbook()
    w = b.add_sheet('Ünï')
    date, time, stamp, money = [xlwt.easyxf(num_format_str=x) for x in ('DD.MM.YYYY', 'h:mm', 'yyyy-mm-dd hh:mm:ss', '#,##0.00 "days"')]
    for j, x in enumerate(['a', 'long', 'date', 'time', 'stamp', 'money', 'bool', 'formula', 'rich']):
        w.write(0, j, x)
    for i in range(1, 4001):
        w.write(i, 0, i)
        w.write(i, 1, ('ж' if i % 3 == 0 else 'é' if i % 3 == 1 else 'x') * (i % 97) + str(i))
        w.write(i, 2, dt.date(2024, 1, 1) + dt.timedelta(days=i), date)
        w.write(i, 3, 0.25, time)
        w.write(i, 4, NOW, stamp)
        w.write(i, 5, i / 4, money)
        w.write(i, 6, i % 2 == 0)
        w.write(i, 7, xlwt.Formula('1+1'))
        w.write_rich_text(i, 8, ['pl', ('ain', xlwt.easyfont('bold true'))])
    b.add_sheet('Empty')
    b.save(path('w.xls'))
    same('xlwt: sheets and types', types('w.xls'), [('Ünï', '4000', [('a', 'BIGINT'), ('long', 'VARCHAR'), ('date', 'DATE'), ('time', 'TIME'), ('stamp', 'TIMESTAMP'), ('money', 'DOUBLE'), ('bool', 'BOOLEAN'), ('formula', 'VARCHAR'), ('rich', 'VARCHAR')]), ('Empty', '0', [])])
    got = rows('w.xls')
    want = [[str(i), ('ж' if i % 3 == 0 else 'é' if i % 3 == 1 else 'x') * (i % 97) + str(i), str(dt.date(2024, 1, 1) + dt.timedelta(days=i)), '06:00:00', '2024-02-29 13:30:05', repr(i / 4), 'true' if i % 2 == 0 else 'false', '', 'plain'] for i in range(1, 4001)]
    same('xlwt: rows, with texts over the ends of records', got, want)
    b = xlwt.Workbook()
    w = b.add_sheet('s')
    for i in (5, 3, 9, 1, 0):
        w.write(i, 0, i)
    b.save(path('order.xls'))
    same('xls: rows', rows('order.xls', 'stop_at_empty=false'), [['0'], ['1'], [None], ['3'], [None], ['5'], [None], [None], [None], ['9']])


def test_types():
    styles = '<numFmts><numFmt numFmtId="170" formatCode="[$-407]d\\.\\ mmmm\\ yyyy;@"/><numFmt numFmtId="171" formatCode="0.0&quot; days&quot;"/><numFmt numFmtId="172" formatCode="[h]:mm"/><numFmt numFmtId="173" formatCode="yyyy-mm-dd\\Thh:mm:ss.000"/><numFmt numFmtId="174" formatCode="[Red]General"/><numFmt numFmtId="175" formatCode="h:mm AM/PM"/></numFmts>'
    styles += '<cellStyleXfs><xf numFmtId="14"/></cellStyleXfs><cellXfs>%s</cellXfs>' % ''.join('<xf numFmtId="%d"/>' % i for i in (0, 14, 170, 171, 172, 173, 174, 175, 22, 46))
    xlsx('t.xlsx', '<row r="1">%s</row><row r="2">%s</row>' % (''.join(s(c + '1', c) for c in 'ABCDEFGHIJ'), ''.join(n(c + '2', '45351.5' if c in 'FI' else '0.5' if c in 'EHJ' else '45351', i) for i, c in enumerate('ABCDEFGHIJ'))), styles=styles)
    same('formats of numbers', [x[1] for x in types('t.xlsx')[0][2]], ['BIGINT', 'DATE', 'DATE', 'BIGINT', 'INTERVAL', 'TIMESTAMP', 'BIGINT', 'TIME', 'TIMESTAMP', 'INTERVAL'])
    same('their values', rows('t.xlsx'), [['45351', '2024-02-29', '2024-02-29', '45351', '12:00:00', '2024-02-29 12:00:00', '45351', '12:00:00', '2024-02-29 12:00:00', '12:00:00']])
    cols = {
        'BIGINT': ['1', '-5', '1234567890123456789', '1E3'], 'DOUBLE': ['1', '2.5', '-1E-3', '1E300'], 'BOOLEAN': [True, False, True, None], 'VARCHAR': ['1', 'text', '3', None],
    }
    want = {'BIGINT': ['1', '-5', '1234567890123456789', '1000'], 'DOUBLE': ['1.0', '2.5', '-0.001', '1e+300'], 'BOOLEAN': ['true', 'false', 'true', None], 'VARCHAR': ['1', 'text', '3', None]}
    t = '<row r="1">%s</row>' % ''.join(s('ABCD'[j] + '1', k) for j, k in enumerate(cols))
    for i in range(4):
        t += '<row r="%d">' % (i + 2)
        for j, v in enumerate(x[i] for x in cols.values()):
            ref = 'ABCD'[j] + str(i + 2)
            t += '' if v is None else '<c r="%s" t="b"><v>%d</v></c>' % (ref, v) if isinstance(v, bool) else s(ref, v) if v == 'text' else n(ref, v)
        t += '</row>'
    xlsx('t.xlsx', t)
    same('types by values', (types('t.xlsx')[0][2], rows('t.xlsx')), ([(k, k) for k in cols], [[want[k][i] for k in cols] for i in range(4)]))
    dates = '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs>'
    xlsx('t.xlsx', '<row>%s</row>' % s('A1', 'd') + ''.join('<row>%s</row>' % n('A%d' % (i + 2), v, '1') for i, v in enumerate(('1', '59', '60', '61', '2958465'))), styles=dates)
    same('the first days of 1900', rows('t.xlsx'), [['1900-01-01'], ['1900-02-28'], ['1900-02-28'], ['1900-03-01'], ['9999-12-31']])
    xlsx('t.xlsx', '<row>%s</row><row>%s</row><row>%s</row>' % (s('A1', 'd'), n('A2', '45351', 1), n('A3', '45351.25', 1)), styles=dates)
    same('a date with a time makes the column a TIMESTAMP', rows('t.xlsx'), [['2024-02-29 00:00:00'], ['2024-02-29 06:00:00']])


def test_odd():
    strings = '<si><t xml:space="preserve"> a </t></si><si><r><t>ri</t></r><r><rPr><b/></rPr><t xml:space="preserve">ch </t></r><rPh sb="0" eb="1"><t>NOT</t></rPh><phoneticPr fontId="1"/></si><si/><si><t>x_x000D_y&#10;&lt;&#x41;</t></si>'
    row = '<row><c t="s"><v>0</v></c><c t="s"><v>1</v></c><c t="s"><v>2</v></c><c t="s"><v>3</v></c><c t="str"><f>A&amp;B</f><v>f&amp;g</v></c><c t="e"><v>#N/A</v></c><c t="b"><v>1</v></c><c t="d"><v>2024-02-29T01:02:03Z</v></c><c r="K9"><v> 7 </v></c><c/></row>'
    xlsx('o.xlsx', '<row r="1" ht="3"/>' + row.replace('<row>', '<row r="3">') + '<row/>', strings=strings)
    same('cells without places, rich text, phonetic parts, formulas, errors', rows('o.xlsx', 'header=false'), [[' a ', 'rich ', '', 'x\ry\n<A', 'f&g', None, 'true', '2024-02-29 01:02:03', None, None, '7']])
    same('names without a header', [x[0] for x in types('o.xlsx', 'header=false')[0][2]], [c + '3' for c in 'ABCDEFGHIJK'])
    t = '<?xml version="1.0" encoding="UTF-8"?>\n<!-- a <row> --><x:worksheet xmlns:x="http://purl.oclc.org/ooxml/spreadsheetml/main"><x:cols><x:col min="1"/></x:cols>\n <x:sheetData>\n<x:row x:r="2" foo="a>b"><x:c r=\'B2\' t="inlineStr"><x:is><x:t><![CDATA[<n&m>]]></x:t></x:is></x:c></x:row>\n<x:row r="3"><x:c r="B3" ><x:v>1<!-- 5 -->2</x:v ></x:c></x:row></x:sheetData><x:mergeCells/></x:worksheet>'
    xlsx('p.xlsx', t)
    same('prefixes, remarks, CDATA', (types('p.xlsx'), rows('p.xlsx')), ([('S', '1', [('<n&m>', 'BIGINT')])], [['12']]))
    u = t.replace('UTF-8', 'UTF-16').replace('n&m', 'ñ€😀')
    for enc, mark in (('utf-16-le', b'\xff\xfe'), ('utf-16-be', b'\xfe\xff')):
        xlsx('p.xlsx', mark + u.encode(enc))
        same('XML in ' + enc, types('p.xlsx'), [('S', '1', [('<ñ€😀>', 'BIGINT')])])
    xlsx('p.xlsx', t.replace('UTF-8', 'windows-1252').replace('n&m', 'ñ€').encode('cp1252'))
    same('XML in windows-1252', types('p.xlsx'), [('S', '1', [('<ñ€>', 'BIGINT')])])
    xlsx('m.xlsm', [s('A1', 'x').join(('<row>', '</row>')), '', '<row>%s</row>' % n('A1', 5)], sheets=[('b', ''), ('a &amp; "q"'.replace('"', '&quot;'), 'state="veryHidden"'), ('0', '')], prefix='odd/', book='<workbookPr date1904="0"/>')
    same('sheets in their order, other folders', types('m.xlsm'), [('b', '0', [('x', 'VARCHAR')]), ('a & "q"', '0', []), ('0', '1', [('A1', 'BIGINT')])])
    xlsx('g.xlsx', '<row r="1">%s</row><row r="2">%s</row><row r="1048576">%s</row>' % (s('A1', 'a'), n('A2', 1), n('A1048576', 2)))
    same('the last row there can be', (types('g.xlsx', 'stop_at_empty=false')[0][1], rows('g.xlsx')), ('1048575', [['1']]))
    for what, sheet, part in [('row 0', '<row r="0"/>', 'not possible'), ('a row too far', '<row r="99999999999999999999"/>', 'not possible'), ('rows backwards', '<row r="5"/><row r="4"/>', 'row 4 comes after row 5'), ('a column too far', '<row>%s</row>' % n('XFE1', 1), 'beyond column XFD'), ('an end in the middle', '<?xml version="1.0"?><worksheet><sheetData><row><c><v>1', 'ends'), ('definitions', '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><worksheet/>', 'DTD')]:
        xlsx('e.xlsx', sheet)
        has(what, types('e.xlsx'), part)


def test_table():
    # Where the table is, and whether its first row holds names.
    def look(name, grid, *a, types_too=False):
        t = ''
        for i, r in enumerate(grid):
            c = ''.join('' if v is None else s('%s%d' % ('ABCDEFG'[j], i + 1), v) if isinstance(v, str) else n('%s%d' % ('ABCDEFG'[j], i + 1), v) for j, v in enumerate(r))
            t += '<row r="%d">%s</row>' % (i + 1, c) if c else ''
        xlsx('l.xlsx', t)
        x = types('l.xlsx', *a)
        return x if isinstance(x, str) else ([y[0] for y in x[0][2]], rows('l.xlsx', *a))
    e = [None]
    same('empty rows and columns in front', look('', [e, e, [None, None, 'a', 'b'], [None, None, 1, 'x']]), (['a', 'b'], [['1', 'x']]))
    same('the end is an empty row', look('', [['a', 'b'], [1, 2], e, ['note']]), (['a', 'b'], [['1', '2']]))
    same('unless it is not to be', look('', [['a', 'b'], [1, 2], e, ['note']], 'stop_at_empty=false'), (['a', 'b'], [['1', '2'], [None, None], ['note', None]]))
    same('a title with a gap', look('', [['Report'], ['of today'], e, ['a', 'b'], [1, 2]]), (['a', 'b'], [['1', '2']]))
    same('a title without one', look('', [['Report'], ['a', 'b', 'c'], [1, 2, 3]]), (['a', 'b', 'c'], [['1', '2', '3']]))
    same('only a title', look('', [['Report']]), (['Report'], []))
    same('numbers alone have no names', look('', [[1, 2], [3, 4]]), (['A1', 'B1'], [['1', '2'], ['3', '4']]))
    same('all text: names', look('', [['name', 'city'], ['Ann', 'Rom'], ['Bob', 'Rom']]), (['name', 'city'], [['Ann', 'Rom'], ['Bob', 'Rom']]))
    same('all text, and the first row comes up again', look('', [['Ann', 'Rom'], ['Cy', 'Bern'], ['Bob', 'Rom']]), (['A1', 'B1'], [['Ann', 'Rom'], ['Cy', 'Bern'], ['Bob', 'Rom']]))
    same('years are no names by themselves', look('', [['c', 2019, 2020], ['a', 1, 2]])[0], ['A1', 'B1', 'C1'])
    same('but they can be', look('', [['c', 2019, 2020], ['a', 1, 2]], 'header=true'), (['c', '2019', '2020'], [['a', '1', '2']]))
    same('header=false', look('', [['a', 'b'], [1, 2]], 'header=false'), (['A1', 'B1'], [['a', 'b'], ['1', '2']]))
    same('names twice or missing', look('', [['a', None, 'A', 'a', 'a_1'], [1, 2, 3, 4, 5]])[0], ['a', 'B1', 'A_1', 'a_2', 'a_1_1'])
    same('normalize_names', look('', [['Net (EUR)', '2 x', 'OK'], [1, 2, 3]], 'normalize_names=true')[0], ['net_eur', '_2_x', 'ok'])
    grid = [['x', 'a', 'b'], [9, 1, 2], [9, 3, 4], [9, 5, 6]]
    same('range', look('', grid, 'range=B1:C3'), (['a', 'b'], [['1', '2'], ['3', '4']]))
    same('range of columns', look('', grid, 'range=C:C'), (['b'], [['2'], ['4'], ['6']]))
    same('range of rows', look('', grid, 'range=2:3'), (['A2', 'B2', 'C2'], [['9', '1', '2'], ['9', '3', '4']]))
    same('range from a cell on', look('', grid, 'range=B3'), (['B3', 'C3'], [['3', '4'], ['5', '6']]))
    same('a range that is larger', look('', grid, 'range=C3:E9'), (['C3', 'D3', 'E3'], [['4', None, None], ['6', None, None]]))
    has('no range', look('', grid, 'range=B:A1:C'), 'range is something like A1:C10')
    has('an unknown option', look('', grid, 'colour=red'), '.xlsx has no option colour')
    grid = [['a']] + [[i] for i in range(20)] + [['odd']] + [[2.5], [7, 8]]
    has('what does not fit the first rows', look('', grid, 'sample_size=5'), 'cell A22 is \'odd\', but the first')
    same('ignore_errors', look('', grid, 'sample_size=5', 'ignore_errors=true')[1][-4:], [['19'], [None], [None], ['7']])
    same('all_varchar', look('', grid, 'all_varchar=true', 'sample_size=5', 'ignore_errors=true')[1][-3:], [['odd'], ['2.5'], ['7']])
    same('all rows', look('', grid, 'sample_size=-1')[1][-3:], [['odd', None], ['2.5', None], ['7', '8']])
    has('a column that comes late', look('', [['a']] + [[i] for i in range(9)] + [[1, 2]], 'sample_size=5'), 'cell B11 is outside')
    same('an empty column is text', look('', [['a', 'b'], [1, None]]) and types('l.xlsx')[0][2][1], ('b', 'VARCHAR'))
    same('or a number', types('l.xlsx', 'empty_as_varchar=false')[0][2][1], ('b', 'DOUBLE'))


def test_ods():
    c = lambda kind, **k: '<table:table-cell office:value-type="%s"%s/>' % (kind, ''.join(' office:%s="%s"' % (a.replace('_', '-'), b) for a, b in k.items()))
    p = lambda t, x='': '<table:table-cell office:value-type="string"%s>%s</table:table-cell>' % (x, t)
    t = '<table:tracked-changes><table:table-cell-content-change><table:table-cell office:value-type="float" office:value="99"/></table:table-cell-content-change></table:tracked-changes>'
    t += '<table:table table:name="A&amp;b"><office:forms/><table:table-column table:number-columns-repeated="16384"/>'
    t += '<table:table-row table:number-rows-repeated="1000"><table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
    t += '<table:table-header-rows><table:table-row>%s</table:table-row></table:table-header-rows>' % ''.join(p('<text:p>%s</text:p>' % x) for x in 'abcdefgh')
    t += '<table:table-row table:number-rows-repeated="2">' + c('float', value='1.5') + c('percentage', value='0.25') + c('currency', value='3', currency='EUR') + c('date', date_value='2024-02-29') + c('date', date_value='2024-02-29T01:02:03.5') + c('time', time_value='PT25H30M05.5S') + c('boolean', boolean_value='true')
    t += p('<office:annotation><text:p>NOT</text:p></office:annotation><text:p>a <text:span>b</text:span><text:s text:c="3"/>c<text:tab/>d</text:p><text:p/><text:p>  e  f<text:line-break/><text:a>g</text:a></text:p>') + '<table:table-cell table:number-columns-repeated="16000"/></table:table-row>'
    t += '<table:table-row-group><table:table-row>' + '<table:covered-table-cell table:number-columns-repeated="2"/>' + c('float', value='7') + '<table:table-cell table:number-columns-repeated="2"/>' + c('time', time_value='PT0H0M1S') + '<table:table-cell office:value-type="string" office:string-value="" calcext:value-type="error"><text:p>#N/A</text:p></table:table-cell><table:table-cell office:value-type="string" office:string-value="given"><text:p>shown</text:p></table:table-cell></table:table-row></table:table-row-group>'
    t += '<table:table-row table:number-rows-repeated="1047572"><table:table-cell table:style-name="x" table:number-columns-repeated="16384"/></table:table-row></table:table><table:table table:name="2"/><table:table table:name="3"><table:table-row>%s</table:table-row></table:table>' % c('float', value='1')
    ods('h.ods', t)
    line = ['1.5', '0.25', '3', '2024-02-29', '2024-02-29 01:02:03.5', '25:30:05.5', 'true', 'a b   c\td\n\n e f\ng']
    same('ods: sheets', types('h.ods'), [('A&b', '3', list(zip('abcdefgh', ['DOUBLE', 'DOUBLE', 'BIGINT', 'DATE', 'TIMESTAMP', 'INTERVAL', 'BOOLEAN', 'VARCHAR']))), ('2', '0', []), ('3', '1', [('A1', 'BIGINT')])])
    same('ods: rows', rows('h.ods'), [line, line, [None, None, '7', None, None, '00:00:01', None, 'given']])
    same('ods: the third sheet', rows('h.ods', 'sheet=3'), [['1']])
    many = '<table:table table:name="t"><table:table-row table:number-rows-repeated="99999999999"><table:table-cell office:value-type="string" table:number-columns-repeated="99999999999"><text:p>%s</text:p></table:table-cell></table:table-row></table:table>'
    ods('h.ods', many % ('x' * 100000))
    has('ods: a small file with a huge row', types('h.ods'), 'more than 256 MB of text')
    ods('h.ods', many % '<text:s text:c="999999999999"/>')
    has('ods: a small file with a huge text', types('h.ods'), 'more than 256 MB of text')


def test_refused():
    ods('c.ods', '', {'META-INF/manifest.xml': '<manifest:manifest xmlns:manifest="m"><manifest:file-entry manifest:full-path="content.xml"><manifest:encryption-data/></manifest:file-entry></manifest:manifest>'})
    has('ods: encrypted', types('c.ods'), 'encrypted with a password')
    open(path('a.xls'), 'wb').write(b'<html><table><tr><td>1</td></tr></table></html>')
    has('xls: a web page', types('a.xls'), 'web page')
    xlsx('a.xlsx', '')
    shutil.copy(path('a.xlsx'), path('b.xls'))
    has('xls: an .xlsx', types('b.xls'), 'newer .xlsx')
    open(path('b.xls'), 'wb').write(struct.pack('<HHHHHHII', 0x809, 16, 0x600, 5, 0, 0, 0, 0) + struct.pack('<HHHHH', 0x2f, 6, 1, 1, 1) + b'\0' * 50)
    has('xls: encrypted', types('b.xls'), 'encrypted with a password')
    open(path('b.xlsx'), 'wb').write(cfb('EncryptedPackage', b'x' * 5000))
    has('xlsx: encrypted', types('b.xlsx'), 'encrypted with a password')
    open(path('b.xlsx'), 'wb').write(cfb('Workbook', b'x' * 5000))
    has('xlsx: an .xls', types('b.xlsx'), 'older .xls')
    open(path('b.xlsx'), 'wb').write(b'')
    has('xlsx: empty', types('b.xlsx'), 'empty')
    open(path('b.xlsx'), 'wb').write(b'a,b\n1,2\n' * 9)
    has('xlsx: something else', types('b.xlsx'), 'no zip archive')
    xlsx('b.xlsx', '<?xml version="1.0"?><worksheet><sheetData>' + '<a/>' * 80000000)
    has('xlsx: a bomb', types('b.xlsx'), 'looks like an attack')


def cfb(name, d):
    """A compound file with one stream."""
    n = (len(d) + 511) // 512
    h = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\0' * 16 + struct.pack('<HHHHH', 62, 3, 0xfffe, 9, 6) + b'\0' * 10 + struct.pack('<IIIIIIII', 1, n, 0, 4096, 0xfffffffe, 0, 0xfffffffe, 0) + struct.pack('<I', n + 1) + b'\xff' * 432
    e = lambda t, kind, child, at, size: (t.encode('utf-16-le') + b'\0' * 64)[:64] + struct.pack('<HBBIII', len(t) * 2 + 2, kind, 1, 0xffffffff, 0xffffffff, child) + b'\0' * 36 + struct.pack('<IQ', at, size)
    f = b''.join(struct.pack('<I', i + 1 if i + 1 < n else 0xfffffffe) for i in range(n)) + struct.pack('<II', 0xfffffffe, 0xfffffffd)
    return h + d.ljust(n * 512, b'\0') + (e('Root Entry', 5, 1, 0xfffffffe, 0) + e(name, 2, 0xffffffff, 0, len(d))).ljust(512, b'\0') + f.ljust(512, b'\xff')


def test_biff():
    # BIFF5 has texts in a code page; and here the rows are not in order.
    rec = lambda i, d: struct.pack('<HH', i, len(d)) + d
    lab = lambda r, c, t: rec(0x204, struct.pack('<HHHH', r, c, 0, len(t)) + t)
    globs = rec(0x809, struct.pack('<HHHH', 0x500, 5, 0, 0)) + rec(0x42, struct.pack('<H', 1251)) + rec(0x22, struct.pack('<H', 1)) + rec(0x41e, struct.pack('<HB', 170, 8) + b'dd.mm.yy') + rec(0xe0, struct.pack('<HH', 0, 0) + b'\0' * 12) + rec(0xe0, struct.pack('<HH', 0, 170) + b'\0' * 12)
    name = 'Лист'.encode('cp1251')
    at = len(globs) + 4 + 7 + len(name) + 4
    body = rec(0x809, struct.pack('<HHHH', 0x500, 16, 0, 0)) + rec(0x203, struct.pack('<HHHd', 2, 1, 1, 100.0)) + rec(0x27e, struct.pack('<HHHI', 2, 0, 0, (-12345 << 2 & 0xffffffff) | 3)) + lab(0, 0, 'имя'.encode('cp1251')) + lab(0, 1, b'b') + lab(0, 2, b'c')
    body += rec(0xbd, struct.pack('<HHHIHIH', 1, 0, 0, 5 << 2 | 2, 1, 0x40000000 | 0, 1)) + rec(0x809, b'\0' * 8) + rec(0x203, struct.pack('<HHHd', 1, 0, 0, 77.0)) + rec(0x0a, b'')
    body += rec(0x06, struct.pack('<HHHBBBBBBH', 1, 2, 0, 0, 0, 0, 0, 0, 0, 0xffff) + b'\0' * 8) + rec(0x207, struct.pack('<H', 3) + 'да!'.encode('cp1251')) + rec(0x06, struct.pack('<HHHBBBBBBH', 2, 2, 0, 2, 0, 7, 0, 0, 0, 0xffff) + b'\0' * 8) + rec(0x0a, b'')
    open(path('five.xls'), 'wb').write(cfb('Book', (globs + rec(0x85, struct.pack('<IBBB', at, 0, 0, len(name)) + name) + rec(0x0a, b'') + body).ljust(4096, b'\0')))
    same('xls: BIFF5', (types('five.xls'), rows('five.xls')), ([('Лист', '2', [('имя', 'DOUBLE'), ('b', 'DATE'), ('c', 'VARCHAR')])], [['5.0', '1904-01-03', 'да!'], ['-123.45', '1904-04-10', None]]))


def test_write():
    xlsx('l.xlsx', ''.join('<row>%s%s</row>' % (n('A%d' % (i + 1), i), n('B%d' % (i + 1), i * 2)) for i in range(70000)))
    for f, m in (('xls', 65536),):
        has('%s: too many rows' % f, desk('convert', path('l.xlsx'), path('many.' + f)), 'holds %d rows with its header, and there are more' % m)
        same('%s: split' % f, (desk('convert', path('l.xlsx'), path('many.' + f), 'to.split=true'), [x[0] for x in types('many.' + f)], len(rows('many.' + f)), rows('many.' + f, 'sheet=S (2)')[-1]), ('', ['S', 'S (2)'], 65535, ['69999', '139998']))
    for f in ('xlsx', 'ods', 'xls'):
        same('%s: sheet_row_limit' % f, (desk('convert', path('l.xlsx'), path('many.' + f), 'to.split=true', 'to.sheet_row_limit=30000', 'to.header=false', 'to.sheet=x/y'), [x[0] for x in types('many.' + f)], rows('many.' + f, 'sheet=x_y (3)')[0]), ('', ['x_y', 'x_y (2)', 'x_y (3)'], ['60000', '120000']))
        has('%s: its limit' % f, desk('convert', path('l.xlsx'), path('many.' + f), 'to.sheet_row_limit=2000000'), 'sheet_row_limit is up to')
    xlsx('l.xlsx', '<row><c><v>1</v></c></row>' * 1048576)
    for f in ('xlsx', 'ods'):
        has('%s: too many rows' % f, desk('convert', path('l.xlsx'), path('many.' + f)), 'holds 1048576 rows with its header, and there are more')
        same('%s: as many as there can be' % f, (desk('convert', path('l.xlsx'), path('many.' + f), 'to.header=false'), types('many.' + f, 'sample_size=-1')), ('', [('S', '1048576', [('A1', 'BIGINT')])]))
    xlsx('l.xlsx', '<row>%s</row>' % ''.join('<c><v>1</v></c>' for i in range(300)))
    has('xls: too many columns', desk('convert', path('l.xlsx'), path('many.xls')), 'holds 256 columns, and this table has 300')
    same('300 columns', (desk('convert', path('l.xlsx'), path('many.ods')), len(rows('many.ods')[0])), ('', 300))
    xlsx('l.xlsx', '<row>%s</row>' % s('A1', 'x' * 32768))
    has('xlsx: a text that is too long', desk('convert', path('l.xlsx'), path('many.xlsx'), 'header=false'), 'a cell holds up to 32767 characters, and this text has 32768')
    xlsx('l.xlsx', '')
    for f in ('xlsx', 'xls', 'ods'):
        same('%s: an empty sheet' % f, (desk('convert', path('l.xlsx'), path('none.' + f)), types('none.' + f)), ('', [('S', '0', [])]))
    # Rows without a value stay.
    xlsx('l.xlsx', '<row>%s</row><row>%s</row><row r="5">%s</row>' % (s('A1', 'a'), n('A2', 1), n('A5', 2)))
    for f in ('xlsx', 'xls', 'ods'):
        same('%s: NULL in all columns' % f, (desk('convert', path('l.xlsx'), path('null.' + f), 'stop_at_empty=false'), rows('null.' + f)), ('', [['1'], [None], [None], ['2']]))


def test_damage():
    if not openpyxl:
        return
    make_data()
    r = random.Random(5)
    for f in ('xlsx', 'xls', 'ods'):
        desk('convert', path('data.xlsx'), path('good.' + f))
        d = open(path('good.' + f), 'rb').read()
        worst = ''
        for i in range(150):
            x = bytearray(d)
            for _ in range(r.choice((1, 1, 3, 20))):
                x[r.randrange(len(x))] = r.randrange(256)
            if r.random() < 0.2:
                x = x[:r.randrange(len(x))]
            open(path('bad.' + f), 'wb').write(x)
            t = desk('dump', path('bad.' + f))
            if t.startswith('CRASH'):
                worst = 'file %d: %s' % (i, t)
        same('%s: damaged files' % f, worst, '')


try:
    for k, f in list(globals().items()):
        if k.startswith('test_') and ONLY in k:
            f()
finally:
    shutil.rmtree(DIR, ignore_errors=True)
print('%d failed' % bad if bad else 'all is well')
sys.exit(1 if bad else 0)
