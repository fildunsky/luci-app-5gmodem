"""Cross-compile the Windows GUI bootstrap and render the shared signal artwork."""
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from PIL import Image, ImageDraw

from tray import artwork

HERE = Path(__file__).resolve().parent


def icons(app, destination):
    def save(name, bars, scale):
        image = Image.new("RGBA", (256, 256))
        pen = ImageDraw.Draw(image)
        for bar, color in bars:
            x, y, w, h, r = (float(bar[k]) * scale for k in ('x', 'y', 'width', 'height', 'rx'))
            pen.rounded_rectangle((x, y, x + w - 1, y + h - 1), r, fill=color)
        image.save(destination / (name + '.ico'), sizes=[(i, i) for i in (16, 20, 24, 32, 40, 48, 64, 128, 256)])

    svg = ElementTree.parse(app / 'desktop/linux/5gmodem.svg')
    save('app', [(node.attrib, node.get('fill', '#2fb885')) for node in svg.iter('{http://www.w3.org/2000/svg}rect')], 4)
    data = artwork()
    for level, ink in enumerate(data['colors']):
        for style, color in [('color', ink), ('dark', '#22262a'), ('light', '#f4f6fa')]:
            bars = [(dict(bar, x=bar['x'] + 1.6, y=bar['y'] + 8, width=bar['width'] - 1.5, rx=1.5),
                     color + ('ff' if i < level else '63')) for i, bar in enumerate(data['bars'])]
            save(f'{style}-{level}', bars, 256 / 48)
    (destination / 'levels').write_bytes(bytes(data['levels']))


def compile_launcher(app, base, arch):
    dest = app / 'tray'
    dest.mkdir()
    icons(app, dest)
    machine, target = {'amd64': ('i386:x86-64', 'x86_64'), 'arm64': ('arm64', 'aarch64')}[arch]
    with TemporaryDirectory() as work:
        def command(*args):
            run(args, cwd=work, check=True)

        libraries = []
        for dll, symbols in [('kernel32', 'GetModuleFileNameW\nExitProcess'),
                             ('user32', 'MessageBoxW'), ('shell32', 'ShellExecuteW')]:
            Path(work, 'imports.def').write_text(f'LIBRARY {dll}.dll\nEXPORTS\n{symbols}\n')
            libraries.append(dll + '.lib')
            command('llvm-dlltool', '-m', machine, '-d', 'imports.def', '-l', libraries[-1])
        Path(work, 'app.rc').write_text(f'1 ICON "{dest / "app.ico"}"\n')
        command('llvm-rc', '/fo', 'app.res', 'app.rc')
        command('clang', '--target=' + target + '-pc-windows-msvc', '-Os', '-ffreestanding',
                '-c', HERE / 'launcher.c', '-o', 'app.obj')
        command('lld-link', '/nodefaultlib', '/entry:entry', '/subsystem:windows', '/timestamp:0',
                '/out:' + str(base / '5gmodem.exe'), 'app.obj', 'app.res', *libraries)
