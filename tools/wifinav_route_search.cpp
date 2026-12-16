// Exact CPU complement to CUDA segment integration. No geometry heuristics here:
// only reverse Dijkstra verification and boolean cap feasibility use this kernel.
#include <Python.h>
#include <queue>
#include <vector>
#include <cmath>
#include <algorithm>
#include <functional>
#include <stdexcept>
#include <limits>
using namespace std;
namespace {
struct Label {long node;double cost, tail;int need;size_t parent;};
using Item=pair<double,size_t>;
constexpr size_t NIL=numeric_limits<size_t>::max();
void check(bool b){if(!b) throw runtime_error("unexpected route graph format");}
double number(PyObject *o){
    double v=PyFloat_AsDouble(o);
    check(!PyErr_Occurred() && isfinite(v) && v>=0.);
    return v;
}
PyObject* solve(PyObject *graph,long start,long goal,double cap,bool existence){
    check(PyList_Check(graph));
    const long n=PyList_GET_SIZE(graph);
    check(start>=0 && start<n && goal>=0 && goal<n);
    vector<vector<size_t>> fronts(n);
    vector<Label> labels{{start,0.,0.,0,NIL}};
    fronts[start].push_back(0);
    priority_queue<Item,vector<Item>,greater<Item>> q;
    q.push({0.,0});
    while(!q.empty()){
        auto idx=q.top().second;q.pop();
        Label cur=labels[idx];
        const auto &live=fronts[cur.node];
        if(find(live.begin(),live.end(),idx)==live.end()) continue;
        if(cur.node==goal){
            vector<long> path;
            for(size_t k=idx;k!=NIL;k=labels[k].parent) path.push_back(labels[k].node);
            PyObject *p=PyList_New(path.size());
            if(!p) return nullptr;
            for(size_t i=0;i<path.size();++i){
                auto v=PyLong_FromLong(path[path.size()-i-1]);
                if(!v){Py_DECREF(p);return nullptr;}
                PyList_SET_ITEM(p,i,v);
            }
            return Py_BuildValue("Nd",p,cur.cost);
        }
        PyObject *adj=PyList_GET_ITEM(graph,cur.node);
        check(PyList_Check(adj));
        for(Py_ssize_t k=0;k<PyList_GET_SIZE(adj);++k){
            auto e=PyList_GET_ITEM(adj,k);
            check(PyTuple_Check(e) && PyTuple_GET_SIZE(e)==4);
            long v=PyLong_AsLong(PyTuple_GET_ITEM(e,0));check(v>=0 && v<n);
            auto runs=PyTuple_GET_ITEM(e,2);
            check(PyTuple_Check(runs) && number(PyTuple_GET_ITEM(e,3))==.05);
            double tail=cur.tail,price=cur.cost+number(PyTuple_GET_ITEM(e,1));
            int need=cur.need;
            bool ok=true;
            for(Py_ssize_t l=0;l<PyTuple_GET_SIZE(runs);++l){
                auto r=PyTuple_GET_ITEM(runs,l);
                check(PyTuple_Check(r) && PyTuple_GET_SIZE(r)==2);
                double d=number(PyTuple_GET_ITEM(r,1));
                auto bad=PyTuple_GET_ITEM(r,0);check(PyBool_Check(bad));
                if(bad==Py_True){
                    tail+=d;if(tail>cap){ok=false;break;}
                    need=500;
                }else if(need){
                    double credit=floor(d*10000.);
                    if(credit>=need){tail=0.;need=0;}
                    else{tail+=d;need-=int(credit);}
                }
            }
            if(!ok) continue;
            auto &f=fronts[v];
            for(size_t j:f){
                const auto &x=labels[j];
                if(x.tail<=tail && x.need<=need && (existence || x.cost<=price)){ok=false;break;}
            }
            if(!ok) continue;
            f.erase(remove_if(f.begin(),f.end(),[&](size_t j){
                const auto &x=labels[j];
                return tail<=x.tail && need<=x.need && (existence || price<=x.cost);
            }),f.end());
            q.push({existence?tail:price,labels.size()});
            f.push_back(labels.size());
            labels.push_back({v,price,tail,need,idx});
        }
    }
    Py_RETURN_NONE;
}
}
extern "C" PyObject* route_check(PyObject *graph,long start,long goal,double cap,int existence){
    try {return solve(graph,start,goal,cap,existence);}
    catch(const exception &ex){if(!PyErr_Occurred())PyErr_SetString(PyExc_ValueError,ex.what());return nullptr;}
}
