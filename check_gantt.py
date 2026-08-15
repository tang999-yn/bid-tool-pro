"""Quick check if gantt can be extracted from saved output"""
import re, json, os, glob

files = glob.glob('output/bid_output_*.md')
latest = max(files, key=os.path.getmtime)
print('File:', latest, '-', os.path.getsize(latest), 'bytes')

with open(latest, 'r', encoding='utf-8') as f:
    text = f.read()

# Same logic as main.py _extract_schedule_json
m = re.search(r'```json\s*\n(.*?)```', text, re.DOTALL)
if m:
    raw = m.group(1).strip()
    raw = re.sub(r',\s*}', '}', raw)
    raw = re.sub(r',\s*]', ']', raw)
    data = json.loads(raw)
    print('EXTRACTED:', len(data.get('tasks', [])), 'tasks')
    print('Title:', data.get('title', 'N/A'))
    print('Start:', data.get('start_date', 'N/A'))
else:
    print('NOT FOUND')
