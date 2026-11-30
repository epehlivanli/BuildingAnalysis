"""Launch the local 3D InSAR Explorer with explicit configuration and prepared-store roots."""
import argparse
import os
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--config-dir', type=Path, default=ROOT/'viewer/configs')
    parser.add_argument('--data-root', type=Path, default=ROOT/'data/sunny_isles/processed')
    parser.add_argument('--stdlib', action='store_true', help='Use the standard-library HTTP server')
    args = parser.parse_args()
    os.environ['BUILDINGANALYSIS_CONFIG_DIR'] = str(args.config_dir.resolve())
    os.environ['BUILDINGANALYSIS_DATA_ROOT'] = str(args.data_root.resolve())
    sys.path.insert(0, str(ROOT))
    from viewer.backend import main as server
    if args.stdlib:
        server.app = None
    print(f'http://127.0.0.1:{args.port}', flush=True)
    from viewer.backend.data_access import CATALOG
    if not CATALOG:
        print('No authorized example data found. Place the Sunny Isles example in data/sunny_isles/ or supply --data-root; see README.', flush=True)
    server.serve(port=args.port)

if __name__ == '__main__':
    main()
