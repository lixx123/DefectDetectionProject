"""Compare two completed H3 runs, including pre-filter NPZs and rendered previews."""
import argparse
import hashlib
import json
from pathlib import Path


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def compare(before, after):
    def artifacts(root):
        data = json.loads((root/'input/inputs.json').read_text(encoding='utf8'))
        cfg = data['input']
        folder = root/'runs/FAST_V3'/cfg['sample_id']/'A1'
        required = ['MEDIUM_LARGE_FINAL_OBJECTS.csv', 'SIZE_ALL_CANDIDATES.csv',
                    'SIZE_NORMAL_CANDIDATES.csv', 'candidate_stats.json',
                    'BAND_DN_WINDOWS.json', 'SIZE_NORMAL.png']
        receipt = json.loads((folder/'edge_spot_receipt.json').read_text(encoding='utf8'))
        if not receipt.get('skipped'):
            required += ['EDGE_PRIMARY_CANDIDATES.csv', 'EDGE_REVIEW_REMAINDERS.csv', 'EDGE_PRIMARY.png']
        for name in required:
            if not (folder/name).is_file():
                raise FileNotFoundError(folder/name)
        files = [f for f in folder.rglob('*') if f.is_file() and
                 (f.suffix in ('.npz', '.png', '.csv', '.html') or
                  f.name in ('candidate_stats.json', 'BAND_DN_WINDOWS.json'))
                 and f.name != 'function_times.csv']
        hashes = {f.relative_to(folder).as_posix(): digest(f) for f in files}
        for name in ('detect.npy', 'stats.npy', 'fused.npy'):
            hashes['input/'+name] = digest(root/'input'/name)
        config = json.loads((folder/'frozen_run_config.json').read_text(encoding='utf8'))
        contract = dict(raw=cfg['raw_sha256'], plan=data['plan'], specs=cfg['specs'],
                        mode=config['threshold_mode'], postprocess=config['postprocess'],
                        primary=receipt['primary_count'], review=receipt['review_count'])
        audit = folder/'edge_partition_audit.json'
        if audit.exists():
            partitions = json.loads(audit.read_text(encoding='utf8'))
            for record in partitions:
                record['audit'].pop('seconds', None)
            contract['partitions'] = partitions
        return hashes, contract

    a, ca = artifacts(before)
    b, cb = artifacts(after)
    diff = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    if diff or ca != cb:
        raise ValueError(f'Changed outputs: {diff}; contract identical: {ca == cb}')
    return dict(primary=ca['primary'], review=ca['review'], files=len(a),
                masks=sum(k.endswith('.npz') for k in a), sha256=a)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    result = compare(args.before, args.after)
    args.report.write_text(json.dumps(result, indent=2), encoding='utf8')
    print({k: v for k, v in result.items() if k != 'sha256'})
