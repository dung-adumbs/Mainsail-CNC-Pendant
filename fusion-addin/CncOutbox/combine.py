"""Join ordered single-tool posts into one runnable job file. No Fusion or machine calls.

Fusion for personal use posts one tool per program, so the add-in posts each
tool stage separately and joins them here, on the PC, before upload.

At every tool change the joined file:
  * has already retracted to the declared travel plane (checked below),
  * keeps the stage's own M400 + M5 (spindle stopped),
  * runs CNC_TOOL_CHANGE, which re-checks clearance, stops the spindle and pauses,
  * then continues with the next stage, whose own M3 S... starts the spindle and
    waits for RPM (Klipper spindle barrier) before any cutting move.
Resume therefore never needs to guess an RPM for a tool change.
"""
import json
import re

POST_VERSION = 'Mainsail-CNC-Pendant 0.15'
COMPLETION = ['M400', 'M5', 'RESPOND MSG="Job complete. Spindle stop commanded."', 'M117 Job complete - spindle stopped']
G1 = re.compile(r'^G1(?:\s+[XYZF][-+]?(?:\d+(?:\.\d*)?|\.\d+))+\s*$')
M3 = re.compile(r'^M3\s+S(\d+(?:\.\d+)?)\s*$')
MAX_BYTES = 64 * 1024 * 1024


def _clean(text, limit=120):
    return re.sub(r'["\r\n\x00-\x1f;]', ' ', str(text)).strip()[:limit]


def _one(text, key, where):
    values = {m.group(1).strip() for m in re.finditer(r'^; ' + re.escape(key) + r':\s*(.*)$', text, re.M)}
    if len(values) != 1:
        raise ValueError(f'{where}: expected one {key} value, found {len(values)}.')
    return values.pop()


def _check_stage(text, where):
    if _one(text, 'CNC_POST_VERSION', where) != POST_VERSION:
        raise ValueError(f'{where}: posted with an older post. Install post {POST_VERSION} and repost.')
    plane = float(_one(text, 'CNC_TRAVEL_PLANE_WORK_Z_MM', where))
    active = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith(';')]
    if active[:2] != ['G90', 'G21'] or not re.fullmatch(r'M220 S\d+(?:\.\d+)?', active[2] if len(active) > 2 else ''):
        raise ValueError(f'{where}: unexpected program start; repost with the canonical post.')
    if active[-len(COMPLETION):] != COMPLETION:
        raise ValueError(f'{where}: unexpected program ending; repost with the canonical post.')
    last_z = None
    first_rpm = None
    for line in active:
        if G1.match(line):
            z = re.search(r'Z([-+]?(?:\d+(?:\.\d*)?|\.\d+))', line)
            if z:
                last_z = float(z.group(1))
        m = M3.match(line)
        if m and first_rpm is None:
            first_rpm = float(m.group(1))
    if last_z is None or last_z < plane - 1e-6:
        raise ValueError(f'{where}: does not finish retracted to its travel plane Z{plane:g}.')
    if first_rpm is None:
        raise ValueError(f'{where}: no spindle M3 command found.')
    return plane, first_rpm


def combine(stages, summary):
    """stages: [{'data': bytes, 'tool': {'number', 'description'}, 'setup': str}] in order.
    summary: {'document', 'setup', 'memo', 'id'}. Returns the joined file bytes."""
    if not stages:
        raise ValueError('Nothing to combine.')
    count = len(stages)
    texts, planes, rpms = [], [], []
    for index, stage in enumerate(stages, 1):
        text = stage['data'].decode('utf-8')
        plane, rpm = _check_stage(text, f'Stage {index}')
        texts.append(text)
        planes.append(plane)
        rpms.append(rpm)
    if any(abs(p - planes[0]) > 1e-6 for p in planes):
        raise ValueError('Stages declare different travel planes. Use one stock setup for the whole job.')
    plane = planes[0]
    header = {'schema': 1, 'id': summary.get('id'), 'document': summary.get('document'),
              'setup': summary.get('setup'), 'stages': count,
              'tools': [stage['tool'].get('number') for stage in stages], 'rpm': rpms}
    out = ['; CNC_COMBINED_V1: ' + json.dumps(header, ensure_ascii=True, separators=(',', ':'), allow_nan=False),
           '; CNC_PROJECT_NAME: ' + _clean(summary.get('document', '')),
           '; CNC_POSTING_MEMO: ' + _clean(summary.get('memo', ''), 200),
           '; CNC_COMBINE_POLICY: tool stages joined on the PC; each tool change retracts, stops the spindle and pauses; '
           'the next stage starts its own spindle before cutting.']
    for index, (stage, text) in enumerate(zip(stages, texts), 1):
        tool = stage['tool']
        number = int(tool.get('number'))
        description = _clean(tool.get('description', ''))
        out.append(f'; CNC_PROJECT_STAGE: {index}/{count} {_clean(stage.get("setup") or summary.get("setup", ""))}')
        out.append(f'; CNC_TOOL_BEGIN Stage {index} T{number} {description}')
        if index > 1:
            out.append(f'RESPOND MSG="Tool change {index}/{count}: fit T{number} {description}, set tool Z, then Resume. '
                       f'Spindle starts at {rpms[index - 1]:.0f} RPM after Resume."')
            out.append(f'CNC_TOOL_CHANGE STAGE={index} TOOL={number} CLEARANCE={plane:.3f}')
        seen_start_speed = False
        for raw in text.splitlines():
            line = raw.strip()
            if index > 1 and not seen_start_speed and re.fullmatch(r'M220 S\d+(?:\.\d+)?', line):
                # Keep the operator's live rapid override; only stage 1 sets the start value.
                seen_start_speed = True
                continue
            if index < count and line in COMPLETION[2:]:
                continue
            out.append(raw.rstrip('\r'))
    data = ('\n'.join(out) + '\n').encode('utf-8')
    if len(data) > MAX_BYTES:
        raise ValueError('Combined job exceeds the 64 MiB transfer limit.')
    return data
