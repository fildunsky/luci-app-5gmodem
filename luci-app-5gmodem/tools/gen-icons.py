#!/usr/bin/env python3
import base64, json, os, sys, urllib.parse
from operator_catalog import ARTWORK, catalog

here = os.path.dirname(os.path.abspath(__file__))
src = os.path.join(here, '..', 'htdocs', 'luci-static', 'resources', 'icons', '5gmodem')
out = os.path.join(here, '..', 'htdocs', 'luci-static', 'resources', 'view', 'modem5g', 'icons.js')

def uri(path):
    data = open(path, 'rb').read()
    if path.endswith('.svg'):
        return 'data:image/svg+xml,' + urllib.parse.quote(data.decode('utf-8'), safe=" =:/;,()-._~!*$@+")
    if path.endswith('.png'):
        return 'data:image/png;base64,' + base64.b64encode(data).decode()
    return None

icons = {}
for name in sorted(os.listdir(src)):
    u = uri(os.path.join(src, name))
    if u:
        icons[name] = u

# Keep catalog originals outside htdocs. Only the embedded copy ships to clients.
index = catalog()
art = {}
for slug in sorted(set(index['names'].values())):
    name = 'op-' + slug + '.svg'
    if name in icons:
        sys.exit('Duplicate SIM icon: ' + name)
    art[name] = uri(str(ARTWORK / name))
prefix = os.path.commonprefix(list(art.values()))
suffix = os.path.commonprefix([value[::-1] for value in art.values()])[::-1]

body = "'use strict';\n'require baseclass';\n\n"
body += "var start = %s, end = %s;\nvar D = {\n" % (json.dumps(prefix), json.dumps(suffix))
body += ",\n".join("\t%s: %s" % (json.dumps(k), json.dumps(v)) for k, v in icons.items())
for name, value in art.items():
    middle = value[len(prefix):len(value) - len(suffix)]
    body += ",\n\t%s: start + %s + end" % (json.dumps(name), json.dumps(middle))
body += "\n};\n\nreturn baseclass.extend({\n\turl: function(p) {\n\t\tvar n = String(p || '').replace(/^.*\\//, '');\n\t\treturn D[n] || L.resource(p);\n\t}\n});\n"

# Keep networkcard self-contained in both LuCI and the desktop runtime.
card = os.path.join(os.path.dirname(out), 'networkcard.js')
with open(card) as f:
    current = f.read()
start = current.index('var simBrands = ')
end = current.index('\n', start)
for slug in set(index['regional'].values()):
    if 'op-' + slug + '.svg' not in icons and 'op-' + slug + '.svg' not in art:
        sys.exit('Missing SIM icon: ' + slug)
generated = current[:start] + 'var simBrands = ' + json.dumps(index, separators=(',', ':')) + ';' + current[end:]
if current != generated:
    if '--check' in sys.argv:
        sys.exit('SIM catalog is out of date: run tools/gen-icons.py')
    with open(card, 'w') as f:
        f.write(generated)

if '--check' in sys.argv:
    cur = open(out).read() if os.path.exists(out) else ''
    if cur != body:
        print('icons.js is out of date: run tools/gen-icons.py')
        sys.exit(1)
    print('icons.js up to date: %d icons' % (len(icons) + len(art)))
    sys.exit(0)

open(out, 'w').write(body)
print('icons.js: %d icons, %d bytes' % (len(icons) + len(art), len(body)))
