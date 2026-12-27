"""算法必需内部源状态只留内存；QA明细只能写qa_full_reference。"""
import io
import zlib
from functools import lru_cache
from collections import Counter
import numpy as np
from common import OUT,dump,csvout
MODE='FAST';ROOT=None;MASKS={};ROWS={};TRACE={};EVENTS=Counter()


# 仅缓存相邻两行左右的窗口。缓存项只读，禁止在不同图像间沿用。
@lru_cache(maxsize=96)
def _source(name):
    data = MASKS[name]
    if isinstance(data, bytes):
        with np.load(io.BytesIO(data)) as z:
            source = z['grouped_source_only_i32']
            source.flags.writeable = False
            return source, tuple(z['core_xyxy'])
    rect, shape, source, _ = data
    return np.frombuffer(zlib.decompress(source), dtype=np.int32).reshape(shape), rect


def reset(mode,root):
 _source.cache_clear()
 global MODE,ROOT
 MODE=mode;ROOT=root;MASKS.clear();ROWS.clear();TRACE.clear();EVENTS.clear()
def put_mask(name,**data):
 keep={k:data[k] for k in ['grouped_source_only_i32','inferred_bridge_i32','core_xyxy']}
 if name in MASKS:
  _source.cache_clear()
 # FAST 中间数组只供当前进程消费；磁盘 QA 和最终 NPZ 格式不变。
 source,bridge=keep['grouped_source_only_i32'],keep['inferred_bridge_i32']
 if MODE=='FAST' and source.dtype==bridge.dtype==np.int32 and source.shape==bridge.shape:
  MASKS[name]=(tuple(keep['core_xyxy']),source.shape,
               zlib.compress(source.tobytes(),1),zlib.compress(bridge.tobytes(),1))
  return
 f=io.BytesIO();np.savez_compressed(f,**keep);MASKS[name]=f.getvalue()
 if MODE=='QA':
  p=ROOT/'tile_masks';p.mkdir(parents=True,exist_ok=True);(p/(name+'.npz')).write_bytes(f.getvalue())
def load(name):
 return _source(name)
def all_data(name):
 if not isinstance(MASKS[name],bytes):
  rect,shape,_,bridge=MASKS[name]
  return dict(core_xyxy=np.asarray(rect),grouped_source_only_i32=_source(name)[0],
              inferred_bridge_i32=np.frombuffer(zlib.decompress(bridge),dtype=np.int32).reshape(shape))
 with np.load(io.BytesIO(MASKS[name])) as z:return {k:z[k].copy() for k in z.files}
def put_rows(name,rows):
 ROWS[name]=rows
 if MODE=='QA':csvout(str((ROOT/'tile_objects'/f'{name}.csv').relative_to(OUT)),rows)
def event(path,body):
 EVENTS['J4_internal_event']+=1
 if MODE=='QA':dump(str(path.relative_to(OUT)),body)
def capture_stage(dest,name,window,core,response,low,high,detection):
 if MODE!='QA':return
 p=ROOT/'stage_audit';p.mkdir(parents=True,exist_ok=True)
 np.savez_compressed(p/(name+'.npz'),core=core,window=window,THRESHOLD_H=detection['maps']['h_original'],POST_FGH=detection['maps']['fused_joint_display'])
