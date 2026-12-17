"""Prepare and finish the Chukyo grandstand and LED establishing shots."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from film37 import opening

# Move laterally toward the home straight, and then into the infield display.
CUTS = (
    ('stand', (149,37,88), (181,7,198), 34, (179,28,102), (194,7,202), 34),
    ('led', (99,28.7,142), (109.55,10.9,88), 26.5, (110,28,135), (109.55,10.8,88), 29),
)


def prepare(root, mode):
    folder = root/'intro-work'
    out = root/'intro'
    opening.CUTS = CUTS
    frames = opening.cameras()
    target = folder/'frames.json'
    if mode=='plan':
        folder.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(frames,indent=2)+'\n',encoding='utf8')
    elif mode=='finish' and json.loads(target.read_bytes())==frames:
        out.mkdir(exist_ok=True)
        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(lambda f:opening.render_one(folder,out,f),frames))
    else:
        raise ValueError('Expected plan or finish with matching camera path')
    print('Chukyo',mode,len(frames),out)


if __name__=='__main__':
    prepare(Path(sys.argv[1]),sys.argv[2])
