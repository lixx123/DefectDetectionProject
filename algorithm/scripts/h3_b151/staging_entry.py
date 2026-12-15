"""Official B151-H3 entry. H3 per-band adaptive thresholds are the only mode.

The run-folder strategy token stays 'A1' so historical outputs remain
addressable. The default is P95/P99.9 per band.
"""
import argparse, os, sys, logging
from pathlib import Path
from prepare_raw import H3_HIGH_QUANTILES, prepare

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--input', required=True, type=Path)
    p.add_argument('--run-output', required=True, type=Path)
    p.add_argument('--edge-spots', choices=('on','off'), default=None,
                   help='Explicit A/B override; omission uses user_config')
    p.add_argument('--high-quantile', type=float, choices=H3_HIGH_QUANTILES, default=.999,
                   help='Per-band H3 high quantile (default: 0.999)')
    p.add_argument('--threshold-mode', choices=('global','local'), default='local',
                   help='Threshold surface: local median+MAD adaptive (default) or global per-band percentile')
    p.add_argument('--associate-fragments', action=argparse.BooleanOptionalAction, default=True, help='Group concentric and aligned fragments in primary results')
    a=p.parse_args()
    if a.associate_fragments:
        from config import user_config
        user_config.H3_ASSOCIATE_FRAGMENTS = True
    tm='b15_pixel' if a.threshold_mode=='global' else 'local'
    if a.edge_spots is not None:
        from config import user_config
        user_config.H3_EDGE_SPOTS_ENABLED = a.edge_spots == 'on'
    raw=a.input.resolve(strict=True)
    output=a.run_output.resolve()
    os.environ['B151_RUN_OUTPUT']=str(output)
    os.environ['B151_RAW']=str(raw)
    (output/'analysis_cache').mkdir(parents=True)
    sys.path.insert(0,str(Path(__file__).resolve().parent/'scripts_v3'))
    from config import user_config
    from parallel_tiles import prepare_workers
    with prepare_workers(user_config.H3_J4_WORKERS) as pool:
        inp,plan=prepare(raw,output/'input',high_quantile=a.high_quantile)
        import detector
        logging.basicConfig(level=logging.INFO)
        detector.one(inp,'A1','MEDIUM_LARGE_FAST',plan,threshold_mode=tm,pool=pool)
    # 大内存中间残差层(Gaussian22/Closing61/DoG, 约1.2GB)可由 RAW 重算，
    # 检测完成后删除，只保留必要结果(最终对象CSV/精确mask/图/指标)。
    for _name in ('residual_gaussian22.npy','residual_closing61.npy','dog.npy'):
        _p=output/'input'/_name
        if _p.exists():_p.unlink()
    detector.dump('access.json',detector.guard.receipt('detector'))


if __name__ == "__main__":
    main()
