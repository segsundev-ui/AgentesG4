"""Export selected, already inspected artworks without changing their content."""
import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--count', type=int, choices=(8, 9), default=8)
    parser.add_argument('images', nargs='+', type=Path)
    args = parser.parse_args()
    paths = [path.resolve(strict=True) for path in args.images]
    if len(paths) != args.count or len(set(paths)) != len(paths):
        parser.error('Informe exatamente o número de imagens distintas na ordem final.')
    if args.output.exists():
        parser.error('Escolha uma pasta de saída nova para não sobrescrever arte revisada.')
    prepared = []
    for path in paths:
        with Image.open(path) as source:
            if source.width != source.height:
                parser.error(f'Imagem precisa ser quadrada: {path}')
            clean = Image.new('RGB', source.size, 'white')
            rgba = source.convert('RGBA')
            clean.paste(rgba, mask=rgba.getchannel('A'))
            prepared.append(clean.resize((1200, 1200), Image.Resampling.LANCZOS))
    args.output.mkdir(parents=True)
    manifest = []
    for index, (source, image) in enumerate(zip(paths, prepared), 1):
        target = args.output / f'{index:02}.jpg'
        image.save(target, 'JPEG', quality=94, optimize=True)
        manifest.append({'position': index, 'source': str(source), 'file': str(target.resolve()),
                         'sha256': hashlib.sha256(target.read_bytes()).hexdigest()})
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == '__main__':
    main()
