#!/usr/bin/env python3
# actualizar_ingles.py — Inglés YA Dashboard
# Uso: python actualizar_ingles.py              (mes actual)
#      python actualizar_ingles.py --mes 2026-05 (mes específico)

import os, json, csv, io, re, sys, argparse, calendar
import requests
from datetime import datetime, date
from zoneinfo import ZoneInfo

# La cuenta de Meta está en hora del Pacífico: el mes se corta con esa zona para no perder
# las últimas horas del último día. Las horas que ve el equipo van en hora de CDMX.
TZ_META = ZoneInfo('America/Los_Angeles')
TZ_MX   = ZoneInfo('America/Mexico_City')

# ─── ARGUMENTOS ──────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser()
parser.add_argument('--mes', default=None, help='Mes a procesar YYYY-MM (default: mes actual)')
args = parser.parse_args()

if args.mes:
    year, month = map(int, args.mes.split('-'))
    ultimo_dia  = calendar.monthrange(year, month)[1]
    HOY         = date(year, month, ultimo_dia)
    MES_ACTUAL  = args.mes
else:
    HOY        = datetime.now(TZ_META).date()
    MES_ACTUAL = HOY.strftime('%Y-%m')

# ─── CONFIG ──────────────────────────────────────────────────────────────────
TOKEN      = os.environ.get('TOKEN_INGLES_YA', '')
AD_ACCOUNT = 'act_181774505226108'
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
API_BASE   = 'https://graph.facebook.com/v19.0'

SHEET_SEG_ID  = '1mlIqrmxvEou-occ3Osv7DJv_O_jvU0c-'
# GID por mes — agregar cada mes nuevo aqui
SHEET_SEG_GIDS = {
    '2026-05': '1913702244',
    '2026-06': '768692381',
    '2026-07': '1235374062',
    '2026-08': '686971736',
    '2026-09': '701082000',
    '2026-10': '1957826242',
}
MESES_ES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio',
            'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']


def buscar_gid_mes(sheet_id, mes):
    """Busca en el Sheet la pestaña con el nombre del mes (ej. 'Noviembre').
    Antes se caía a la pestaña de JUNIO cuando faltaba el GID del mes nuevo
    y metía inscritos falsos; ahora, si no existe la pestaña, devuelve None
    y el seguimiento del mes queda vacío hasta que Yolanda la cree."""
    nombre = MESES_ES[int(mes[5:7]) - 1].lower()
    try:
        html = requests.get(f'https://docs.google.com/spreadsheets/d/{sheet_id}/htmlview', timeout=20).text
        for n, gid in re.findall(r'\{name: "([^"]+)", pageUrl: "[^"]*?gid=(\d+)', html):
            if n.strip().lower().startswith(nombre):
                return gid
    except Exception as e:
        print(f'  AVISO: no pude listar pestañas del Sheet: {e}')
    return None


SHEET_SEG_GID = SHEET_SEG_GIDS.get(MES_ACTUAL) or buscar_gid_mes(SHEET_SEG_ID, MES_ACTUAL)
if not SHEET_SEG_GID:
    print(f'  AVISO: el Sheet de seguimiento no tiene pestaña de {MES_ACTUAL}; agenda/inscritos quedan sin datos')
SHEET_AGE_ID  = '1MtKus1GkNxZGriSN2Ku5kNNaaROK6hoL'
SHEET_AGE_GIDS = {
    'LINDAVISTA': '60143132',
    'IZTACALCO':  '1436665808',
    'ERMITA':     '801240161',
}

SUCURSALES = ['LINDAVISTA', 'IZTACALCO', 'ERMITA']

# ─── HELPERS ─────────────────────────────────────────────────────────────────
def si(v, d=0):
    try: return int(str(v).replace(',', '').strip() or d)
    except: return d

def sf(v, d=0.0):
    try: return float(str(v).replace(',', '').strip() or d)
    except: return d

def money(v, d=0.0):
    """Convierte celdas de dinero a float, sin importar si Vic las tecleó
    como '$14,239.00' (coma=miles, punto=decimales) o como '29.568' /
    '891,00' (formato mixto que a veces captura a mano). Antes esta función
    solo quitaba $/espacios y asumía SIEMPRE coma=miles, punto=decimal — eso
    interpretaba '29.568' como 29.568 pesos (÷1000) y '891,00' como 89100
    pesos (x100) en vez de 29,568 y 891. Ahora detecta el formato real de
    cada celda antes de convertir."""
    s = re.sub(r'[^0-9.,\-]', '', str(v)).strip()
    if s in ('', '-', '.', ','):
        return d
    try:
        tiene_coma = ',' in s
        tiene_punto = '.' in s
        if tiene_coma and tiene_punto:
            # El último separador que aparece es el decimal; el otro es de miles.
            if s.rfind(',') > s.rfind('.'):
                s = s.replace('.', '').replace(',', '.')   # 1.234,56 -> 1234.56
            else:
                s = s.replace(',', '')                      # 1,234.56 -> 1234.56
        elif tiene_coma:
            entero, _, frac = s.rpartition(',')
            # 3 dígitos exactos tras la coma y hay parte entera -> separador de
            # miles ('29,568' -> 29568). Si no, es coma decimal ('891,00'/'45,5').
            s = s.replace(',', '') if (entero and len(frac) == 3) else s.replace(',', '.')
        elif tiene_punto:
            entero, _, frac = s.rpartition('.')
            # Mismo criterio pero con punto: '29.568'/'12.000' -> miles;
            # '29.50' (2 dígitos, centavos normales) se deja como decimal.
            if entero and len(frac) == 3:
                s = s.replace('.', '')
        return float(s) if s not in ('', '-', '.') else d
    except: return d

MESES_TXT = {
    '01':'Enero','02':'Febrero','03':'Marzo','04':'Abril','05':'Mayo','06':'Junio',
    '07':'Julio','08':'Agosto','09':'Septiembre','10':'Octubre','11':'Noviembre','12':'Diciembre'
}

def parse_fecha(s):
    s = str(s).strip()
    # '%Y/%m/%d': así exporta Google algunas fechas tecleadas a mano (ej. '2026/11/9', 18 nov 2026)
    for fmt in ('%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d', '%Y/%m/%d', '%d/%m/%y', '%d-%m-%y'):
        try: return datetime.strptime(s, fmt).date()
        except: pass
    return None

def fetch_csv_sheet(sheet_id, gid):
    url = f'https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}'
    try:
        r = requests.get(url, timeout=20)
        if r.status_code == 200:
            return r.text
        print(f'  AVISO: Sheet HTTP {r.status_code}')
        return None
    except Exception as e:
        print(f'  ERROR al leer Sheet: {e}')
        return None

# ─── META ADS ────────────────────────────────────────────────────────────────
class MetaAPIError(Exception):
    pass

def meta_get(endpoint, params):
    params['access_token'] = TOKEN
    r = requests.get(f'{API_BASE}/{endpoint}', params=params, timeout=30)
    j = r.json()
    if 'error' in j:
        err = j['error']
        raise MetaAPIError(f"{err.get('message', '?')} (code {err.get('code', '?')})")
    return j

def time_range():
    return json.dumps({'since': f'{MES_ACTUAL}-01', 'until': HOY.strftime('%Y-%m-%d')})

# ─── MENSAJES ORGÁNICOS (Messenger e Instagram Direct) ───────────────────────
# La pauta de Inglés YA manda a WhatsApp, así que las conversaciones que llegan por Messenger o por
# Instagram Direct son orgánicas. El tablero es PÚBLICO: aquí solo se guardan conteos, nunca nombres,
# teléfonos ni textos de los mensajes. Pide un token con pages_messaging e instagram_manage_messages
# (el usuario del sistema de la automatización de posts) en TOKEN_PAGINA_INGLES_YA.
PAGE_ID = '109298348207188'
TOKEN_PAGINA = os.environ.get('TOKEN_PAGINA_INGLES_YA', '').strip()


class MensajesError(RuntimeError):
    pass


def _graph_paginas(ruta, token, params):
    """GET a la Graph API con paginación (devuelve un generador de elementos)."""
    url, p = f'{API_BASE}/{ruta}', dict(params, access_token=token)
    while url:
        j = requests.get(url, params=p, timeout=30).json()
        if 'error' in j:
            raise MensajesError(f"{j['error'].get('message', '?')} (code {j['error'].get('code', '?')})")
        yield from j.get('data', [])
        url, p = j.get('paging', {}).get('next'), None   # la URL «next» ya trae los parámetros


def _fecha_mx(iso):
    return datetime.strptime(iso[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=ZoneInfo('UTC')).astimezone(TZ_MX)


def fetch_mensajes_organicos():
    """Conversaciones de Messenger e Instagram del mes: nuevas por día (la primera la escribió la
    persona y fue este mes), activas en el mes y cuántas esperan respuesta (el último mensaje es de la
    persona). Devuelve None si no hay token."""
    if not TOKEN_PAGINA:
        return None
    r = requests.get(f'{API_BASE}/{PAGE_ID}', params={'fields': 'access_token', 'access_token': TOKEN_PAGINA},
                     timeout=30).json()
    if 'error' in r or not r.get('access_token'):
        raise MensajesError(r.get('error', {}).get('message', 'no se obtuvo el token de la página'))
    token_pagina = r['access_token']
    anio, mes = map(int, MES_ACTUAL.split('-'))
    inicio = datetime(anio, mes, 1, tzinfo=TZ_MX)
    fin = datetime(anio + (mes == 12), mes % 12 + 1, 1, tzinfo=TZ_MX)

    salida = {'ok': True, 'actualizado': datetime.now(TZ_MX).strftime('%d/%m/%Y %H:%M')}
    for plataforma in ('messenger', 'instagram'):
        res = dict(nuevas=0, activas=0, sin_responder=0, por_dia={}, historico_vacio=True)
        campos = 'updated_time,message_count,messages.limit(1){created_time,from}'
        for conv in _graph_paginas(f'{PAGE_ID}/conversations', token_pagina,
                                   {'platform': plataforma, 'fields': campos, 'limit': 50}):
            res['historico_vacio'] = False
            actualizada = _fecha_mx(conv['updated_time'])
            if actualizada < inicio:
                break                       # vienen de la más reciente a la más vieja
            if actualizada >= fin:
                continue
            res['activas'] += 1
            ultimo = (conv.get('messages', {}).get('data') or [{}])[0]
            if ultimo.get('from', {}).get('id') not in (None, PAGE_ID):
                res['sin_responder'] += 1
            # El primer mensaje de la conversación: los mensajes vienen del más nuevo al más viejo.
            mensajes = list(_graph_paginas(f"{conv['id']}/messages", token_pagina,
                                           {'fields': 'created_time,from', 'limit': 100}))
            if not mensajes:
                continue
            primero = mensajes[-1]
            creada = _fecha_mx(primero['created_time'])
            if inicio <= creada < fin and primero.get('from', {}).get('id') != PAGE_ID:
                res['nuevas'] += 1
                dia = creada.strftime('%Y-%m-%d')
                res['por_dia'][dia] = res['por_dia'].get(dia, 0) + 1
        salida[plataforma] = res
    return salida

def fetch_campanas():
    tr = time_range()
    resp = meta_get(f'{AD_ACCOUNT}/campaigns', {
        'fields': f'name,status,effective_status,daily_budget,insights.time_range({tr}){{spend,impressions,reach,actions}}',
        'limit':  100,
    })
    out = []
    for c in resp.get('data', []):
        ins   = ((c.get('insights') or {}).get('data') or [{}])[0]
        leads = next((si(a['value']) for a in ins.get('actions', [])
                      if a['action_type'] == 'onsite_conversion.messaging_conversation_started_7d'), 0)
        gasto = sf(ins.get('spend', 0))
        out.append({
            'id':              c['id'],
            'nombre':          c['name'],
            'status':          c['status'],
            'effective_status': c.get('effective_status', c['status']),
            'presupuesto_dia': round(sf(c.get('daily_budget', 0)) / 100, 2),
            'gasto':           round(gasto, 2),
            'impresiones':     si(ins.get('impressions', 0)),
            'alcance':         si(ins.get('reach', 0)),
            'leads':           leads,
            'cpl':             round(gasto / leads, 2) if leads else 0,
        })
    return out

def fetch_adsets():
    tr = time_range()
    resp = meta_get(f'{AD_ACCOUNT}/adsets', {
        'fields': f'name,status,effective_status,daily_budget,campaign_id,insights.time_range({tr}){{spend,actions}}',
        'limit':  200,
    })
    out = []
    for a in resp.get('data', []):
        ins   = ((a.get('insights') or {}).get('data') or [{}])[0]
        leads = next((si(x['value']) for x in ins.get('actions', [])
                      if x['action_type'] == 'onsite_conversion.messaging_conversation_started_7d'), 0)
        gasto = sf(ins.get('spend', 0))
        out.append({
            'nombre':          a['name'],
            'status':          a['status'],
            # effective_status dice PAUSED también cuando lo que está en pausa es la campaña
            'effective_status': a.get('effective_status', a['status']),
            'campaign_id':     a.get('campaign_id', ''),
            'presupuesto_dia': round(sf(a.get('daily_budget', 0)) / 100, 2),
            'gasto':           round(gasto, 2),
            'leads':           leads,
            'cpl':             round(gasto / leads, 2) if leads else 0,
        })
    return out

def fetch_diario_meta():
    resp = meta_get(f'{AD_ACCOUNT}/insights', {
        'fields':         'date_start,spend,actions',
        'time_increment': 1,
        'time_range':     time_range(),
        'level':          'account',
        'limit':          60,
    })
    out = {}
    for d in resp.get('data', []):
        leads = next((si(a['value']) for a in d.get('actions', [])
                      if a['action_type'] == 'onsite_conversion.messaging_conversation_started_7d'), 0)
        out[d['date_start']] = {'leads': leads, 'gasto': round(sf(d.get('spend', 0)), 2)}
    return out

def fetch_totales_cuenta():
    """Totales del mes a nivel cuenta. Incluyen campañas archivadas, que /campaigns no devuelve."""
    resp = meta_get(f'{AD_ACCOUNT}/insights', {
        'fields':     'spend,actions',
        'time_range': time_range(),
        'level':      'account',
    })
    d = (resp.get('data') or [{}])[0]
    leads = next((si(a['value']) for a in d.get('actions', [])
                  if a['action_type'] == 'onsite_conversion.messaging_conversation_started_7d'), 0)
    return {'leads': leads, 'gasto': round(sf(d.get('spend', 0)), 2)}

MINIATURAS_DIR = os.path.join(BASE_DIR, 'miniaturas')
EXT_IMG = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'image/avif': 'avif', 'image/gif': 'gif'}

def miniatura_local(ad_id, url):
    """Las ligas de miniatura de Meta vencen en unos días y los meses cerrados se quedaban sin
    imagen. Se guarda una copia por anuncio en miniaturas/ y el dashboard usa esa ruta. Si no se
    puede descargar, se deja la liga de Meta como antes."""
    for ext in EXT_IMG.values():
        if os.path.exists(os.path.join(MINIATURAS_DIR, f'{ad_id}.{ext}')):
            return f'miniaturas/{ad_id}.{ext}'
    if not url:
        # /ads no devuelve los archivados: se pide el creativo directo por id
        try:
            ad = meta_get(ad_id, {'fields': 'creative.thumbnail_width(480).thumbnail_height(480){thumbnail_url}'})
            url = (ad.get('creative') or {}).get('thumbnail_url', '')
        except MetaAPIError:
            return ''
    if not url:
        return ''
    try:
        r = requests.get(url, timeout=20)
    except requests.RequestException:
        return url
    ext = EXT_IMG.get(r.headers.get('Content-Type', '').split(';')[0].strip())
    if r.status_code != 200 or not ext:
        return url
    os.makedirs(MINIATURAS_DIR, exist_ok=True)
    with open(os.path.join(MINIATURAS_DIR, f'{ad_id}.{ext}'), 'wb') as f:
        f.write(r.content)
    return f'miniaturas/{ad_id}.{ext}'

def fetch_anuncios():
    """Ranking de anuncios del mes con su miniatura: qué video o imagen trae más leads y a qué costo."""
    resp = meta_get(f'{AD_ACCOUNT}/insights', {
        'level':      'ad',
        'fields':     'ad_id,ad_name,campaign_name,adset_name,spend,impressions,ctr,actions',
        'time_range': time_range(),
        'limit':      500,
    })
    filas = resp.get('data', [])
    info = {}
    if filas:
        ads = meta_get(f'{AD_ACCOUNT}/ads', {
            'fields': 'id,effective_status,creative.thumbnail_width(480).thumbnail_height(480){thumbnail_url,object_type}',
            'limit':  500,
        })
        info = {a['id']: a for a in ads.get('data', [])}
    out = []
    for f in filas:
        gasto = sf(f.get('spend', 0))
        if gasto <= 0:
            continue
        leads = next((si(a['value']) for a in f.get('actions', [])
                      if a['action_type'] == 'onsite_conversion.messaging_conversation_started_7d'), 0)
        ad = info.get(f['ad_id'], {})
        creativo = ad.get('creative') or {}
        out.append({
            'id':          f['ad_id'],
            'nombre':      f.get('ad_name', ''),
            'campana':     f.get('campaign_name', ''),
            'conjunto':    f.get('adset_name', ''),
            'estado':      ad.get('effective_status', 'ARCHIVED'),   # /ads no devuelve los archivados
            'miniatura':   miniatura_local(f['ad_id'], creativo.get('thumbnail_url', '')),
            'gasto':       round(gasto, 2),
            'leads':       leads,
            'cpl':         round(gasto / leads, 2) if leads else 0,
            'ctr':         round(sf(f.get('ctr', 0)), 2),
            'impresiones': si(f.get('impressions', 0)),
        })
    out.sort(key=lambda x: (-x['leads'], x['gasto']))
    return out

# ─── SEGUIMIENTO ─────────────────────────────────────────────────────────────
def corregir_mes_de_plantilla(rows):
    """Si TODOS los encabezados de día traen el mismo mes equivocado, los lee como días del mes que se
    procesa. Pasa cuando la pestaña del mes se copia de la plantilla y no le cambian el mes: noviembre y
    diciembre de 2026 venían con '1/4/2026, 2/4/2026…' (abril). Sin esto el tablero caía al ACUMULADO
    MENSUAL del Excel, cuyas fórmulas dejan días fuera (dic 2026: 40 citas, 2 visitas y 1 inscrito
    contra 45, 4 y 3 de la suma real). Solo corrige si los días van en orden creciente y sin repetirse.
    Devuelve el mes que traía la plantilla, o None si no tocó nada."""
    anio, mes = (int(x) for x in MES_ACTUAL.split('-'))
    patron = re.compile(r'^\s*(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\s*$')
    encabezados = []
    for i, row in enumerate(rows):
        if len(row) > 2 and 'LEADS' in row[2].upper():
            j = 1 if row[1].strip() else 0
            encabezados.append((i, j, patron.match(row[j])))
    if len(encabezados) < 5 or any(m is None for _, _, m in encabezados):
        return None
    meses = {int(m.group(2)) for _, _, m in encabezados}
    dias = [int(m.group(1)) for _, _, m in encabezados]
    if len(meses) != 1 or mes in meses or dias != sorted(dias) or len(set(dias)) != len(dias):
        return None
    for i, j, m in encabezados:
        rows[i][j] = f'{int(m.group(1))}/{mes}/{anio}'
    return meses.pop()


def parse_seguimiento(text):
    """Suma los bloques diarios. Además regresa cuántos encabezados de día hay y cuáles traen una fecha
    ilegible o de otro mes ('raros'): si no hay ninguno raro, la suma de los días está completa."""
    rows    = list(csv.reader(io.StringIO(text)))
    mes_corregido = corregir_mes_de_plantilla(rows)
    totales = {s: dict(leads=0, llamadas=0, no_contesta=0, citas=0, visitas=0, inscritos=0)
               for s in SUCURSALES}
    diario  = {}
    cur_date = None
    encabezados, raros = 0, []

    for row in rows:
        if not any(c.strip() for c in row):
            continue
        col0 = row[0].strip() if row else ''
        col1 = row[1].strip() if len(row) > 1 else ''
        es_encabezado = len(row) > 2 and 'LEADS' in row[2].upper()

        d = parse_fecha(col1) or parse_fecha(col0)
        if d:
            cur_date = d
            if es_encabezado:
                encabezados += 1
                if d.strftime('%Y-%m') != MES_ACTUAL:
                    raros.append(col1 or col0)
            continue
        if es_encabezado:
            encabezados += 1
            raros.append(col1 or col0 or '(sin fecha)')
            continue

        suc, offset = None, None
        if col1.upper() in SUCURSALES:
            suc, offset = col1.upper(), 2
        elif col0.upper() in SUCURSALES:
            suc, offset = col0.upper(), 1

        if not suc or not cur_date or cur_date.strftime('%Y-%m') != MES_ACTUAL:
            continue

        # Columnas: leads, llamadas, %llamadas, no_contesta, %no_contesta,
        #           citas, %citas, cita_efectiva, %cita_ef, %visita, inscritos
        try:
            leads       = si(row[offset + 0])
            llamadas    = si(row[offset + 1])
            no_contesta = si(row[offset + 3])
            citas       = si(row[offset + 5])
            visitas     = si(row[offset + 7])
            inscritos   = si(row[offset + 10])
        except IndexError:
            continue

        t = totales[suc]
        t['leads']       += leads
        t['llamadas']    += llamadas
        t['no_contesta'] += no_contesta
        t['citas']       += citas
        t['visitas']     += visitas
        t['inscritos']   += inscritos

        # Se suma (no se reemplaza): si un encabezado sale ilegible, sus filas caen en el día anterior
        # y antes borraban los datos de ese día en la gráfica diaria.
        ds = cur_date.strftime('%Y-%m-%d')
        dia = diario.setdefault(ds, {}).setdefault(suc, dict(leads=0, llamadas=0, citas=0, visitas=0, inscritos=0))
        for k, v in (('leads', leads), ('llamadas', llamadas), ('citas', citas),
                     ('visitas', visitas), ('inscritos', inscritos)):
            dia[k] += v

    return totales, diario, dict(encabezados=encabezados, raros=raros, mes_corregido=mes_corregido)

def parse_seguimiento_mensual(text):
    """Lee el bloque 'ACUMULADO MENSUAL' (columna 'M', a la derecha del sheet)
    en vez de sumar los bloques diarios uno por uno. Yolanda/CC ya lo calculan
    ahi mismo con formulas de Sheets, por lo que es inmune a typos de fecha en
    las filas diarias (ej. '6/4/2026' en vez de '6/7/2026') y coincide con lo
    que reporta el Contact Center."""
    rows = list(csv.reader(io.StringIO(text)))
    totales = {s: dict(leads=0, llamadas=0, no_contesta=0, citas=0, visitas=0, inscritos=0)
               for s in SUCURSALES}
    cur_section = None

    for row in rows:
        if len(row) <= 19:
            continue
        col18 = row[18].strip() if len(row) > 18 else ''
        if col18 and col18.upper() not in SUCURSALES:
            cur_section = col18.upper()
            continue
        if cur_section != 'M' or col18.upper() not in SUCURSALES:
            continue

        suc = col18.upper()
        try:
            totales[suc] = dict(
                leads       = si(row[19]),
                llamadas    = si(row[20]),
                no_contesta = si(row[22]),
                citas       = si(row[24]),
                visitas     = si(row[26]),
                inscritos   = si(row[29]),
            )
        except IndexError:
            continue

    return totales

def parse_financiero(text):
    """Lee el bloque financiero de cierre de mes que Vic llena a mano en el
    sheet de seguimiento (columnas M/META/FABIÁN/YOLANDA, filas
    GASTOS/INGRESOS/UTILIDAD/TICKET PROM que aparecen al final del embudo
    diario). Cada mes vive en su propia pestaña del Sheet (ver
    SHEET_SEG_GIDS), así que basta con leer ese bloque una vez por texto — no
    hace falta filtrar por nombre de mes. Si el mes aún no tiene ese bloque
    (no ha cerrado o Vic no lo ha llenado), devuelve todo en cero."""
    rows = list(csv.reader(io.StringIO(text)))
    resultado = dict(gasto_meta=0.0, gasto_fabian=0.0, gasto_yolanda=0.0,
                      ingresos=0.0, utilidad=0.0, ticket_prom=0.0)

    for row in rows:
        if not any(c.strip() for c in row):
            continue
        # La etiqueta (GASTOS/INGRESOS/UTILIDAD/TICKET PROM) vive en la
        # columna 19 (0-index), un lugar a la derecha del bloque 'S1'/'M' del
        # embudo (columna 18) — así quedó tecleado a mano en el Sheet.
        col19 = row[19].strip().upper() if len(row) > 19 else ''
        if col19 == 'GASTOS' and len(row) > 22:
            resultado['gasto_meta']    = money(row[20])
            resultado['gasto_fabian']  = money(row[21])
            resultado['gasto_yolanda'] = money(row[22])
        elif col19 == 'INGRESOS' and len(row) > 20:
            resultado['ingresos'] = money(row[20])
        elif col19 == 'UTILIDAD' and len(row) > 20:
            resultado['utilidad'] = money(row[20])
        elif col19 == 'TICKET PROM' and len(row) > 20:
            resultado['ticket_prom'] = money(row[20])

    return resultado

# ─── ASISTENCIA (desde HOJA AGENDA) ──────────────────────────────────────────
def calc_asistencia(agenda, sucursales):
    """Tasa de asistencia real: de las citas registradas en la Hoja Agenda de
    cada sucursal (columna ASIS: SÍ/NO/en blanco), cuántas efectivamente
    acudieron. 'asistio' ahora es tri-estado (True/False/None) para no contar
    una cita sin dato todavía capturado como si fuera un 'no vino'.

    'tasa_asistencia' (la que se muestra como principal) se calcula sobre el
    TOTAL de citas agendadas -- las que aún no tienen SÍ/NO capturado cuentan
    en el denominador como pendientes/no confirmadas, así el % no se ve
    inflado por captura atrasada (pedido de Vic, 2026-08-20). La versión
    'tasa_asistencia_con_dato' (solo sobre citas con SÍ/NO ya capturado) se
    conserva como referencia secundaria."""
    totales = {s: dict(citas_agendadas=0, asistieron=0, no_asistieron=0, sin_dato=0)
               for s in sucursales}
    for a in agenda:
        suc = a.get('sucursal')
        if suc not in totales:
            continue
        totales[suc]['citas_agendadas'] += 1
        asis = a.get('asistio')
        if asis is True:
            totales[suc]['asistieron'] += 1
        elif asis is False:
            totales[suc]['no_asistieron'] += 1
        else:
            totales[suc]['sin_dato'] += 1
    for s in totales:
        t = totales[s]
        con_dato = t['asistieron'] + t['no_asistieron']
        t['tasa_asistencia']          = round(100 * t['asistieron'] / t['citas_agendadas'], 1) if t['citas_agendadas'] else 0.0
        t['tasa_asistencia_con_dato'] = round(100 * t['asistieron'] / con_dato, 1) if con_dato else 0.0
    return totales

# ─── AGENDA ──────────────────────────────────────────────────────────────────
SKIP_KW = ('HOJA AGENDA', 'SUCURSAL:', 'FECHA:')

def tri(v):
    """SÍ/SI -> True, NO -> False, cualquier otra cosa (vacío, 'pendiente',
    etc.) -> None (sin dato todavía). Evita contar 'sin dato' como 'no vino'."""
    v = (v or '').strip().upper()
    if v in ('SÍ', 'SI'):
        return True
    if v == 'NO':
        return False
    return None

def fecha_cita_mes(s):
    """'YYYY-MM' de la fecha de cita ('02/09/26 3:00', '23-09-26 12:00',
    '14/09/2026 9:00'); None si no trae fecha válida."""
    m = re.match(r'^\s*(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})', str(s))
    if not m:
        return None
    dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if yy < 100:
        yy += 2000
    if not (1 <= mm <= 12 and 1 <= dd <= 31):
        return None
    return f'{yy}-{mm:02d}'

def parse_agenda(text, sucursal):
    rows     = list(csv.reader(io.StringIO(text)))
    agenda   = []
    cur_date = None

    for row in rows:
        if not any(c.strip() for c in row):
            continue
        col0      = row[0].strip()
        full_text = ' '.join(row).upper()

        if any(kw in full_text for kw in SKIP_KW):
            continue
        if col0.upper() in ('NOMBRE', 'TEL', 'CORREO', 'CORREO ELECTRÓNICO'):
            continue

        # Detectar fila de fecha (encabezado de sección) — incluye typos como 15-06026
        d = parse_fecha(col0)
        if d:
            cur_date = d
            continue
        if re.match(r'^\s*\d{2}[-/]\d{2}[-/]?\d{2,4}\s*$', col0):
            continue

        nombre = re.sub(r'^(SÍ|SI|NO)\s+', '', col0, flags=re.IGNORECASE).strip()
        if not nombre or len(nombre) < 3:
            continue

        try:
            tel  = row[1].strip() if len(row) > 1 else ''
            fecha= row[3].strip() if len(row) > 3 else ''
            asis = tri(row[4] if len(row) > 4 else '')
            insc = tri(row[5] if len(row) > 5 else '')
            obs  = row[6].strip() if len(row) > 6 else ''
        except Exception:
            continue

        # El mes lo decide la FECHA DE LA CITA (columna D). El encabezado de
        # sección es la fecha de registro y trae typos (26/09 por 26/08), así
        # que solo se usa de respaldo cuando la cita no trae fecha legible
        # (ej. solo la hora "10:00" o "19/809/26").
        mes_fila = fecha_cita_mes(fecha) or (cur_date.strftime('%Y-%m') if cur_date else None)
        if mes_fila != MES_ACTUAL:
            continue

        if nombre and (tel or fecha):
            agenda.append({
                'sucursal':   sucursal,
                'nombre':     nombre,
                'tel':        tel,
                'fecha_cita': fecha,
                'asistio':    asis,
                'inscrito':   insc,
                'obs':        obs,
            })

    return agenda

# ─── GUARDAR HISTÓRICO ────────────────────────────────────────────────────────
def guardar_historico(data):
    # Archivo mensual
    mes_path = os.path.join(BASE_DIR, f'data_{MES_ACTUAL}.json')
    with open(mes_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f'    Guardado: data_{MES_ACTUAL}.json')

    # Índice de meses disponibles
    meses_path = os.path.join(BASE_DIR, 'meses.json')
    meses = []
    if os.path.exists(meses_path):
        try:
            with open(meses_path, 'r', encoding='utf-8') as f:
                meses = json.load(f)
        except: pass
    if MES_ACTUAL not in meses:
        meses.append(MES_ACTUAL)
    meses.sort(reverse=True)
    with open(meses_path, 'w', encoding='utf-8') as f:
        json.dump(meses, f, ensure_ascii=False)

    # Si es el mes actual también actualiza data_ingles.js (para compatibilidad)
    if MES_ACTUAL == datetime.now(TZ_META).strftime('%Y-%m'):
        js_path = os.path.join(BASE_DIR, 'data_ingles.js')
        with open(js_path, 'w', encoding='utf-8') as f:
            f.write('const DATA_INGLES = ')
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write(';\n')
        json_path = os.path.join(BASE_DIR, 'data_ingles.json')
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f'    Guardado: data_ingles.js (mes actual)')

META_INSCRITOS_MKT = 45   # alumnos nuevos que debe aportar MKT al mes

# ─── METAS (leads del mes anterior por sucursal) ─────────────────────────────
def cargar_metas_leads():
    year, month = map(int, MES_ACTUAL.split('-'))
    if month == 1:
        mes_ant = f'{year-1}-12'
    else:
        mes_ant = f'{year}-{month-1:02d}'
    path = os.path.join(BASE_DIR, f'data_{mes_ant}.json')
    if not os.path.exists(path):
        return {s: 0 for s in SUCURSALES}
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
        suc = d.get('sucursales', {})
        return {s: suc.get(s, {}).get('leads', 0) for s in SUCURSALES}
    except Exception:
        return {s: 0 for s in SUCURSALES}

# ─── MAIN ────────────────────────────────────────────────────────────────────
def main():
    print(f'=== INGLÉS YA · {MES_ACTUAL} (proceso: {HOY.strftime("%d/%m/%Y")}) ===\n')

    if not TOKEN:
        print('ERROR: TOKEN_INGLES_YA no está en variables de entorno')
        sys.exit(1)

    # Si Meta API falla (token bloqueado/vencido), NO escribir ceros:
    # conservar los datos Meta del JSON anterior del mes.
    meta_ok = True
    meta_actualizado = datetime.now(TZ_MX).strftime('%d/%m/%Y %H:%M')
    totales_cuenta = None
    try:
        print('[1] Meta Ads — campañas...')
        campanas = fetch_campanas()
        print(f'    {len(campanas)} campañas')

        print('[2] Meta Ads — ad sets...')
        adsets = fetch_adsets()
        print(f'    {len(adsets)} ad sets')

        print('[3] Meta Ads — datos diarios...')
        diario_meta = fetch_diario_meta()
        print(f'    {len(diario_meta)} días con datos')

        totales_cuenta = fetch_totales_cuenta()
        print(f"    Totales de la cuenta: {totales_cuenta['leads']} leads / ${totales_cuenta['gasto']:,.2f}")

        print('[3b] Meta Ads — ranking de anuncios...')
        anuncios = fetch_anuncios()
        print(f'    {len(anuncios)} anuncios con gasto en el mes')
    except MetaAPIError as e:
        meta_ok = False
        print(f'    ERROR Meta API: {e}')
        campanas, adsets, diario_meta, anuncios = [], [], {}, []
        prev_path = os.path.join(BASE_DIR, f'data_{MES_ACTUAL}.json')
        if os.path.exists(prev_path):
            try:
                with open(prev_path, encoding='utf-8') as f:
                    prev = json.load(f)
                campanas    = prev.get('campanas', [])
                adsets      = prev.get('adsets', [])
                diario_meta = prev.get('diario_meta', {})
                anuncios    = prev.get('anuncios', [])
                meta_actualizado = prev.get('meta_actualizado', prev.get('actualizado', ''))
                print(f'    CONSERVANDO datos Meta previos (última actualización Meta: {meta_actualizado})')
            except Exception as e2:
                print(f'    AVISO: no se pudo leer JSON previo: {e2}')
        else:
            print('    AVISO: no hay JSON previo del mes, datos Meta quedan vacíos')

    print('[3c] Mensajes orgánicos (Messenger e Instagram)...')
    mensajes = None
    try:
        mensajes = fetch_mensajes_organicos()
        if mensajes is None:
            print('    Sin TOKEN_PAGINA_INGLES_YA: el tablero avisa que falta conectar el token')
            mensajes = {'ok': False, 'motivo': 'sin_token'}
        else:
            for plat in ('messenger', 'instagram'):
                m = mensajes[plat]
                print(f"    {plat}: {m['nuevas']} nuevas · {m['activas']} activas · {m['sin_responder']} sin responder"
                      + (' · (sin conversaciones visibles: ¿acceso a mensajes apagado?)' if m['historico_vacio'] else ''))
    except (MensajesError, requests.RequestException) as e:
        print(f'    AVISO: no se pudieron leer los mensajes ({e}); se conservan los de la lectura anterior')
        prev_path = os.path.join(BASE_DIR, f'data_{MES_ACTUAL}.json')
        if os.path.exists(prev_path):
            try:
                with open(prev_path, encoding='utf-8') as f:
                    mensajes = json.load(f).get('mensajes')
                if mensajes:
                    mensajes['ok'] = False
            except Exception:
                mensajes = None

    print('[4] Google Sheets — seguimiento diario...')
    mes_plantilla = None   # mes equivocado que traían las fechas del Excel, si se corrigió al leerlas
    csv_seg = fetch_csv_sheet(SHEET_SEG_ID, SHEET_SEG_GID) if SHEET_SEG_GID else None
    if csv_seg:
        totales_diario, diario_suc, info_dias = parse_seguimiento(csv_seg)
        mes_plantilla = info_dias.get('mes_corregido')
        if mes_plantilla:
            print(f"    AVISO: las fechas de los días venían con el mes {info_dias['mes_corregido']} (plantilla sin "
                  f"actualizar); se leen como {MES_ACTUAL}. Conviene corregirlas en el Excel.")
        totales_mensual = parse_seguimiento_mensual(csv_seg)
        hay_mensual = any(v['leads'] for v in totales_mensual.values())
        # Si todas las fechas de los días se leyeron bien, manda la suma de los días: el 18 nov 2026 el
        # ACUMULADO SEMANAL de noviembre dejaba fuera los días 11 y 12 y algunas fórmulas apuntaban a
        # filas de encabezado o de otra sucursal. Si hay fechas ilegibles o de otro mes (el problema de
        # julio y de inicios de noviembre), manda el ACUMULADO MENSUAL que calcula el CC en el Sheet.
        if info_dias['encabezados'] and not info_dias['raros']:
            totales_suc = totales_diario
            dif = {k: (sum(v[k] for v in totales_mensual.values()), sum(v[k] for v in totales_diario.values()))
                   for k in ('leads', 'llamadas', 'citas', 'visitas', 'inscritos')}
            if hay_mensual and any(a != b for a, b in dif.values()):
                print('    AVISO: el ACUMULADO MENSUAL del Sheet no cuadra con la suma de los días ('
                      + ', '.join(f'{k} {a} vs {b}' for k, (a, b) in dif.items() if a != b)
                      + '); se usa la suma de los días')
        elif hay_mensual:
            totales_suc = totales_mensual
            print(f"    AVISO: {len(info_dias['raros'])} días con fecha ilegible o de otro mes "
                  f"({', '.join(info_dias['raros'][:5])}); se usa el ACUMULADO MENSUAL del Sheet")
        else:
            totales_suc = totales_diario
            print('    AVISO: no se encontro bloque ACUMULADO MENSUAL, usando suma diaria')
        insc_total = sum(v['inscritos'] for v in totales_suc.values())
        print(f'    OK - {insc_total} inscritos en el mes')
    else:
        totales_suc = {s: dict(leads=0, llamadas=0, no_contesta=0, citas=0, visitas=0, inscritos=0)
                       for s in SUCURSALES}
        diario_suc = {}

    # ─── Override manual (temporal: mientras se corrigen fechas del Sheet) ──
    # Si existe ajuste_manual.json con el mes actual, reemplaza los totales
    # por sucursal. Eliminar el bloque del mes cuando el Sheet quede corregido.
    ajuste_path = os.path.join(BASE_DIR, 'ajuste_manual.json')
    if os.path.exists(ajuste_path):
        try:
            with open(ajuste_path, encoding='utf-8') as f:
                ajuste = json.load(f)
            mes_aj = ajuste.get(MES_ACTUAL)
            if mes_aj:
                for suc in SUCURSALES:
                    if suc in mes_aj:
                        totales_suc[suc] = mes_aj[suc]
                ins = sum(v.get('inscritos', 0) for v in totales_suc.values())
                cit = sum(v.get('citas', 0) for v in totales_suc.values())
                print(f'    OVERRIDE manual {MES_ACTUAL}: {ins} inscritos, {cit} citas')
        except Exception as e:
            print(f'    AVISO: no se pudo leer ajuste_manual.json: {e}')

    print('[4b] Google Sheets — finanzas del mes (gastos/ingresos)...')
    financiero = parse_financiero(csv_seg) if csv_seg else dict(
        gasto_meta=0.0, gasto_fabian=0.0, gasto_yolanda=0.0,
        ingresos=0.0, utilidad=0.0, ticket_prom=0.0)
    if financiero['ingresos'] or financiero['gasto_fabian']:
        print(f"    OK - Ingresos: ${financiero['ingresos']:,.2f} | "
              f"Gastos (Meta/Fabián/Yolanda): ${financiero['gasto_meta']:,.2f} / "
              f"${financiero['gasto_fabian']:,.2f} / ${financiero['gasto_yolanda']:,.2f}")
    else:
        print('    AVISO: sin bloque de finanzas para este mes todavía (Vic lo llena al cierre)')

    print('[5] Google Sheets — agenda (3 sucursales)...')
    agenda = []
    for suc, gid in SHEET_AGE_GIDS.items():
        csv_age = fetch_csv_sheet(SHEET_AGE_ID, gid)
        if csv_age:
            prospectos = parse_agenda(csv_age, suc)
            agenda.extend(prospectos)
            print(f'    {suc}: {len(prospectos)} prospectos')
        else:
            print(f'    {suc}: sin datos')
    print(f'    Total: {len(agenda)} prospectos')

    print('[5c] Tasa de asistencia (desde Hoja Agenda)...')
    asistencia_suc  = calc_asistencia(agenda, SUCURSALES)
    total_citas_ag  = sum(v['citas_agendadas'] for v in asistencia_suc.values())
    total_asis_ag   = sum(v['asistieron']       for v in asistencia_suc.values())
    total_noasis_ag = sum(v['no_asistieron']    for v in asistencia_suc.values())
    total_sindato_ag= sum(v['sin_dato']         for v in asistencia_suc.values())
    total_con_dato  = total_asis_ag + total_noasis_ag
    tasa_asistencia          = round(100 * total_asis_ag / total_citas_ag, 1) if total_citas_ag else 0.0
    tasa_asistencia_con_dato = round(100 * total_asis_ag / total_con_dato, 1) if total_con_dato else 0.0
    print(f'    {total_asis_ag} asistieron / {total_noasis_ag} no asistieron / {total_sindato_ag} sin dato '
          f'(de {total_citas_ag} citas) = {tasa_asistencia}% asistencia sobre total agendados '
          f'({tasa_asistencia_con_dato}% sobre citas con dato)')

    print('[5b] Metas de leads (mes anterior)...')
    metas_leads = cargar_metas_leads()
    print(f'    {", ".join(f"{k}:{v}" for k,v in metas_leads.items())}')

    total_leads   = totales_cuenta['leads'] if totales_cuenta else sum(c['leads'] for c in campanas)
    total_gasto   = totales_cuenta['gasto'] if totales_cuenta else sum(c['gasto'] for c in campanas)
    total_insc    = sum(v['inscritos'] for v in totales_suc.values())
    total_citas   = sum(v['citas']    for v in totales_suc.values())
    total_visitas = sum(v['visitas']  for v in totales_suc.values())
    cpl           = round(total_gasto / total_leads, 2) if total_leads else 0

    MESES_ES = {
        '01':'Enero','02':'Febrero','03':'Marzo','04':'Abril',
        '05':'Mayo','06':'Junio','07':'Julio','08':'Agosto',
        '09':'Septiembre','10':'Octubre','11':'Noviembre','12':'Diciembre'
    }
    mes_nombre = f"{MESES_ES[MES_ACTUAL[5:]]} {MES_ACTUAL[:4]}"

    # Ticket promedio: usa el que Vic captura a mano (TICKET PROM); si aún no
    # lo llena ese mes, lo calculamos como ingresos / inscritos.
    ticket_promedio = financiero['ticket_prom'] or (
        round(financiero['ingresos'] / total_insc, 2) if total_insc else 0.0)

    # Gasto Meta de la API (el del Sheet se captura a mano y se atrasa: sep-26
    # decía $8,041 con $22,863 reales). Si la API falló, se queda el del Sheet.
    if meta_ok and total_gasto:
        financiero['gasto_meta'] = round(total_gasto, 2)
        financiero['utilidad'] = round(financiero['ingresos'] - financiero['gasto_meta']
                                       - financiero['gasto_fabian'] - financiero['gasto_yolanda'], 2)

    # Fusiona citas_agendadas/asistieron/tasa_asistencia (de la Hoja Agenda)
    # dentro de cada sucursal, junto a los datos del embudo diario.
    for s in SUCURSALES:
        totales_suc.setdefault(s, {})
        totales_suc[s].update(asistencia_suc.get(s, {}))
        # Asistió -> Inscrito con una sola fuente (Hoja Agenda): de los que llegaron, cuántos se
        # inscribieron. Antes se dividían los inscritos del Call Center entre los "asistió" de la
        # Agenda y salían cifras imposibles (1000% en oct-26).
        asis_s = [a for a in agenda if a.get('sucursal') == s and a.get('asistio') is True]
        insc_s = sum(1 for a in asis_s if a.get('inscrito') is True)
        totales_suc[s]['conv_asistio_inscrito'] = round(100 * insc_s / len(asis_s), 1) if asis_s else 0.0

    asis_ag = [a for a in agenda if a.get('asistio') is True]
    insc_ag = sum(1 for a in asis_ag if a.get('inscrito') is True)
    conv_asistio_inscrito = round(100 * insc_ag / len(asis_ag), 1) if asis_ag else 0.0

    data = {
        'actualizado': datetime.now(TZ_MX).strftime('%d/%m/%Y %H:%M'),
        'meta_actualizado': meta_actualizado,
        'meta_ok':     meta_ok,
        'mes':         mes_nombre,
        'mes_id':      MES_ACTUAL,
        'kpis': {
            'leads_meta': total_leads,
            'gasto':      round(total_gasto, 2),
            'cpl':        cpl,
            'citas':      total_citas,
            'visitas':    total_visitas,
            'inscritos':  total_insc,
            'citas_agendadas': total_citas_ag,
            'asistieron':      total_asis_ag,
            'no_asistieron':   total_noasis_ag,
            'sin_dato_asistencia': total_sindato_ag,
            'tasa_asistencia':          tasa_asistencia,
            'tasa_asistencia_con_dato': tasa_asistencia_con_dato,
            'conv_asistio_inscrito':    conv_asistio_inscrito,
            'ingresos':        financiero['ingresos'],
            'ticket_promedio': ticket_promedio,
        },
        'financiero': {
            'ingresos':  financiero['ingresos'],
            'utilidad':  financiero['utilidad'],
            'ticket_promedio': ticket_promedio,
            'gastos': {
                'meta_ads': financiero['gasto_meta'],
                'fabian':   financiero['gasto_fabian'],
                'yolanda':  financiero['gasto_yolanda'],
                'total':    round(financiero['gasto_meta'] + financiero['gasto_fabian'] + financiero['gasto_yolanda'], 2),
            },
        },
        'campanas':    campanas,
        'adsets':      adsets,
        'anuncios':    anuncios,
        'diario_meta': diario_meta,
        'sucursales':  totales_suc,
        'metas_leads':        metas_leads,
        'meta_inscritos_mkt': META_INSCRITOS_MKT,
        'diario_suc':  diario_suc,
        'fechas_mes_plantilla': mes_plantilla,
        'mensajes':    mensajes,
        'agenda':      agenda,
    }

    print('\n[6] Guardando archivos...')
    guardar_historico(data)

    print(f'\nOK Leads: {total_leads} | Gasto: ${total_gasto:,.2f} | CPL: ${cpl:,.2f} | Inscritos: {total_insc}')
    print(f'OK Asistencia: {tasa_asistencia}% | Ingresos: ${financiero["ingresos"]:,.2f} | Ticket prom: ${ticket_promedio:,.2f}')


if __name__ == '__main__':
    main()
