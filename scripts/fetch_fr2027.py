"""Builds fr-2027/averages.json for the French presidential special page. The page reads the tabs
"first_round" and "second_round" (header row + one row per poll question) and computes the
polling averages itself.

  first_round   from the poll database: apopod/fr_p13.ropf (every •SC: P1 row, '&' scenario rows included).
                Falls back to the Sheet's "first_round" tab if the file is missing or has no polls.
  second_round  from the polling Sheet (tab "second_round"), as before. Other Sheet tabs are copied as-is.

Usage: python3 scripts/fetch_fr2027.py <output.json> [<path to fr_p13.ropf>]
Environment:
  GOOGLE_TOKEN       short-lived token from google-github-actions/auth (keyless login)
  FR_PRES_SHEET_ID   repository secret: the polling-average Sheet (optional once first_round comes from apopod)
The Sheet must be shared with ee-sheets-reader@project-6c08a079-4a01-46eb-aaf.iam.gserviceaccount.com (Viewer).
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FIELD = re.compile(r'•([A-Z]+):\s*(\S+)')
RESULT = re.compile(r'(?<![•\w])([^\s•:][^\s:]*):\s*([<>]?\d+(?:[.,]\d+)?)')


def ropf_first_round(text):
    """One row per poll question: [pollster, fieldwork_start, fieldwork_end, sample, {CANDIDATE: share}].
    '&' lines are further scenarios of the poll above (same pollster, dates and sample unless they give their own).
    Lines starting with '‡' (notes) and the candidate key list at the bottom are ignored."""
    rows, head = [], None
    for line in text.splitlines():
        if line.startswith('•PF:'):
            pf = re.search(r'•PF:\s*(.*?)\s*(?=•|$)', line).group(1)
            fields = dict(FIELD.findall(line))
            head = (pf, fields)
            body = line
        elif line.startswith('&') and head:
            pf, fields = head[0], {**head[1], **dict(FIELD.findall(line))}
            body = line[1:]
        else:
            continue
        if fields.get('SC', 'P1') != 'P1':
            continue
        body = re.sub(r'•(PF|C):\s*[^•]*', ' ', body)
        body = re.sub(r'•[A-Z]+:\s*\S+', ' ', body)
        vals = {}
        for k, v in RESULT.findall(body):
            v = v.replace(',', '.')
            vals[k] = (v if v[0] in '<>' else float(v))
        fs, fe = fields.get('FS', ''), fields.get('FE', '') or fields.get('FS', '')
        if vals and (fs or fe):
            try:
                ss = int(float(fields.get('SS', '0')))
            except ValueError:
                ss = 0
            rows.append([pf, fs or fe, fe, ss, vals])
    return rows


def as_tab(rows):
    cands = []
    for r in rows:
        for k in r[4]:
            if k not in cands:
                cands.append(k)
    out = [['pollster', 'fieldwork_start', 'fieldwork_end', 'sample'] + cands]
    out += [r[:4] + [r[4].get(k, '') for k in cands] for r in rows]
    return {'tab': 'first_round', 'rows': out}


def sheet_tabs():
    sheet_id = os.environ.get('FR_PRES_SHEET_ID', '').strip()
    if not sheet_id:
        print('FR_PRES_SHEET_ID not set; no Sheet tabs (second round) read.')
        return []
    from fetch_sheets import API, get  # same keyless login and retry logic as the other Sheets
    meta = get(API + sheet_id + '?fields=sheets.properties(sheetId,title,index)')
    tabs = sorted((s['properties'] for s in meta['sheets']), key=lambda p: p.get('index', 0))
    out = []
    for p in tabs:
        rng = urllib.parse.quote("'" + p['title'].replace("'", "''") + "'", safe='')
        rows = get(API + sheet_id + '/values/' + rng + '?valueRenderOption=UNFORMATTED_VALUE'
                   '&dateTimeRenderOption=SERIAL_NUMBER').get('values', [])  # dates as day numbers: no locale mix-ups
        out.append({'tab': p['title'], 'rows': rows})
        print(f"fr-2027 Sheet tab {p['title']}: {max(len(rows) - 1, 0)} rows")
    return out


def main(dst, ropf):
    try:
        out = sheet_tabs()
    except Exception as e:  # the apopod first round still gets published
        print(f'fr-2027 Sheet not read: {e}')
        out = []
    if ropf and os.path.exists(ropf):
        with open(ropf, encoding='utf-8') as fh:
            rows = ropf_first_round(fh.read())
        if rows:
            out = [t for t in out if t['tab'].strip().lower().replace(' ', '_') != 'first_round'] + [as_tab(rows)]
            print(f'fr-2027 first round from {ropf}: {len(rows)} poll questions, latest {max(r[2] for r in rows)}')
        else:
            print(f'fr-2027: no first-round polls found in {ropf}; keeping the Sheet tab')
    else:
        print(f'fr-2027: {ropf} not found; first round from the Sheet')
    if not out:
        print('fr-2027 averages not built (no data).')
        return
    os.makedirs(os.path.dirname(dst) or '.', exist_ok=True)
    with open(dst, 'w', encoding='utf-8') as fh:
        json.dump({'updated': dt.date.today().isoformat(), 'tabs': out}, fh, ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'fr-2027/averages.json',
         sys.argv[2] if len(sys.argv) > 2 else 'apopod/fr_p13.ropf')
