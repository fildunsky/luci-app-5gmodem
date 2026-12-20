"""Build the same SIM name and network indexes for LuCI, Web and Almond."""
from pathlib import Path
import re


SOURCE = Path(__file__).resolve().parents[1] / 'root/usr/share/5gmodem/operator-brands.list'


def catalog():
    names, codes = {}, {}
    for line in SOURCE.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        slug, aliases, networks, *_ = line.split('|')
        for label in aliases.split(','):
            key = re.sub('[^a-z0-9]', '', label.lower().replace('é', 'e'))
            key = re.sub(r'(lte|[345]g)$', '', key)
            if not key or key in names:
                raise ValueError(label)
            names[key] = slug
        for code in networks.split():
            if not re.fullmatch('[0-9]{5,6}', code) or code in codes:
                raise ValueError(code)
            codes[code] = slug
    # Identical display names are used by unrelated SIMs in these markets.
    regional = {'250tmobile': 'tbank', '404vodafone': 'vi', '405vodafone': 'vi',
                '302virginmobile': 'virginplus'}
    return dict(names=names, codes=codes, regional=regional)
