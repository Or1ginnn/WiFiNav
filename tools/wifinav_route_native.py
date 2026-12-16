"""Use the native verification search only for frozen 5 cm recovery semantics."""
import ctypes as ct
from pathlib import Path
import subprocess
import sys
import sysconfig

from wifinav_grid2 import require
import wifinav_continuous as core
import wifinav_continuous_audit as audit

SOURCE=Path(__file__).with_name('wifinav_route_search.cpp')
ORIGINAL=core.search


def build(path):
    cmd=['c++','-std=c++17','-O3','-ffp-contract=off','-shared','-fPIC',
         '-I'+sysconfig.get_path('include'),str(SOURCE),'-o',str(path)]
    if sys.platform=='darwin':
        cmd+=['-undefined','dynamic_lookup']
    subprocess.run(cmd,check=True)


def native(path):
    f=ct.PyDLL(str(path)).route_check
    f.argtypes=[ct.py_object,ct.c_long,ct.c_long,ct.c_double,ct.c_int]
    f.restype=ct.py_object
    require(core.TICKS_PER_M==10000,'unexpected precision')
    def search(graph,start,goal,cap,coords=None,existence=False):
        if coords is not None:
            return ORIGINAL(graph,start,goal,cap,coords,existence)
        return f(graph,start,goal,cap,int(existence))
    return search


def install(path):
    core.search=audit.search=native(path)
