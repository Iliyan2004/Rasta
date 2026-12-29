//! Customizable Contraction Hierarchies (CCH) for a turn-aware (edge-based) graph.
//!
//! Phase 1 (once per map):   nested-dissection order (geometric, 4 directions) + chordal contraction.
//! Phase 2 (per metric):     customization = triangle enumeration, side by side over the branches of the elimination tree.
//! Phase 3 (per query):      elimination-tree query (no priority queue) + shortcut unpacking.
//! Multi-source / multi-target with per-node offsets so turn-graph snapping works unchanged.

use numpy::{PyArray1, PyReadonlyArray1, PyReadonlyArray2, IntoPyArray};
use pyo3::prelude::*;
use pyo3::pybacked::PyBackedBytes;
use rayon::prelude::*;
use lzma_rust2::{Lzma2Reader, XzReader};
use std::io::Read;
use std::sync::Arc;

const NONE: u32 = u32::MAX;
const INF: f32 = f32::INFINITY;
const DICT: u32 = 1 << 23;          // the largest one the map files are written with

struct Topo {
    n: usize,
    rank: Vec<u32>,        // original id -> rank
    order: Vec<u32>,       // rank -> original id
    first_out: Vec<u32>,   // rank-space upward CSR
    head: Vec<u32>,
    tail: Vec<u32>,
    parent: Vec<u32>,      // elimination tree
    orig_arc: Vec<(u32, bool)>, // original arc -> (cch arc, is forward low->high)
    in_first: Vec<u32>,    // arcs coming into y from below, lowest first
    in_arc: Vec<u32>,
    tasks: Vec<Vec<u32>>,  // separate branches of the elimination tree: done side by side
    top: Vec<u32>,         // what they join into: done after them
}

impl Topo {
    #[inline]
    fn find(&self, y: u32, z: u32) -> u32 {
        let (a, b) = (self.first_out[y as usize] as usize, self.first_out[y as usize + 1] as usize);
        match self.head[a..b].binary_search(&z) {
            Ok(i) => (a + i) as u32,
            Err(_) => NONE,
        }
    }
}

// ---------------------------------------------------------------- nested dissection ordering (Inertial Flow)
/// Minimum vertex separator between the first/last `frac` of nodes projected on a direction,
/// via unit-capacity max-flow on the node-split graph. Returns (separator, sideA, sideB).
fn inertial_flow_cut(nodes: &[u32], loc: &[u32], adj_first: &[u32], adj: &[u32], x: &[f64], y: &[f64],
                     dir: (f64, f64), frac: f64) -> (Vec<u32>, Vec<u32>, Vec<u32>) {
    let k = nodes.len();
    let mut key: Vec<(f64, u32)> = (0..k as u32).map(|i| { let u = nodes[i as usize] as usize; (x[u] * dir.0 + y[u] * dir.1, i) }).collect();
    key.sort_unstable_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
    let ns = ((k as f64) * frac).max(1.0) as usize;
    let mut role = vec![0u8; k]; // 1 = source, 2 = sink
    for &(_, i) in &key[..ns] { role[i as usize] = 1; }
    for &(_, i) in &key[k - ns..] { role[i as usize] = 2; }
    // local adjacency (neighbours inside subset)
    let mut lf = vec![0u32; k + 1];
    let mut la: Vec<u32> = Vec::new();
    for i in 0..k {
        let u = nodes[i] as usize;
        for &w in &adj[adj_first[u] as usize..adj_first[u + 1] as usize] {
            let j = loc[w as usize];
            if j != NONE && j as usize != i { la.push(j); }
        }
        lf[i + 1] = la.len() as u32;
    }
    // flow state: node-internal flow (in->out) and per-directed-neighbour-arc flow
    let mut node_flow = vec![false; k];
    let mut arc_flow = vec![0i8; la.len()];
    // reverse arc index
    let mut rev = vec![0u32; la.len()];
    {
        let mut pos: std::collections::HashMap<(u32, u32), u32> = std::collections::HashMap::with_capacity(la.len());
        for i in 0..k { for a in lf[i]..lf[i + 1] { pos.insert((i as u32, la[a as usize]), a); } }
        for i in 0..k { for a in lf[i]..lf[i + 1] { let j = la[a as usize]; rev[a as usize] = *pos.get(&(j, i as u32)).unwrap_or(&a); } }
    }
    // BFS state over split nodes: id*2 = in, id*2+1 = out
    let mut prev = vec![u32::MAX; 2 * k];
    let mut prev_arc = vec![u32::MAX; 2 * k];
    let mut seen = vec![0u32; 2 * k];
    let mut stamp = 0u32;
    let mut q: Vec<u32> = Vec::with_capacity(2 * k);
    loop {
        stamp += 1; q.clear();
        for i in 0..k { if role[i] == 1 { let o = 2 * i as u32 + 1; seen[o as usize] = stamp; prev[o as usize] = u32::MAX; q.push(o); } }
        let mut found = u32::MAX; let mut h = 0;
        while h < q.len() && found == u32::MAX {
            let v = q[h]; h += 1;
            let i = (v / 2) as usize;
            if v % 2 == 1 {
                // out_i -> in_j for neighbours (inf cap); also residual out_i -> in_i if node_flow[i]
                for a in lf[i]..lf[i + 1] {
                    let j = la[a as usize] as usize;
                    let t = 2 * j as u32;
                    if seen[t as usize] != stamp && arc_flow[a as usize] < 100 {
                        seen[t as usize] = stamp; prev[t as usize] = v; prev_arc[t as usize] = a; q.push(t);
                        if role[j] == 2 { found = t; break; }
                    }
                }
                if node_flow[i] && role[i] == 0 {
                    let t = 2 * i as u32;
                    if seen[t as usize] != stamp { seen[t as usize] = stamp; prev[t as usize] = v; prev_arc[t as usize] = u32::MAX - 1; q.push(t); }
                }
            } else {
                // in_i -> out_i (cap 1 unless source/sink); residual in_i -> out_j if flow j->i on arc
                if role[i] != 0 || !node_flow[i] {
                    let t = v + 1;
                    if seen[t as usize] != stamp { seen[t as usize] = stamp; prev[t as usize] = v; prev_arc[t as usize] = u32::MAX - 2; q.push(t); }
                }
                for a in lf[i]..lf[i + 1] {
                    let r = rev[a as usize] as usize; // arc j->i
                    if arc_flow[r] > 0 {
                        let j = la[a as usize] as usize; let t = 2 * j as u32 + 1;
                        if seen[t as usize] != stamp { seen[t as usize] = stamp; prev[t as usize] = v; prev_arc[t as usize] = r as u32 | 0x8000_0000; q.push(t); }
                    }
                }
            }
        }
        if found == u32::MAX { break; }
        // augment
        let mut v = found;
        while prev[v as usize] != u32::MAX {
            let p = prev[v as usize]; let a = prev_arc[v as usize];
            if a == u32::MAX - 2 { node_flow[(v / 2) as usize] = true; }          // in->out used
            else if a == u32::MAX - 1 { node_flow[(v / 2) as usize] = false; }    // out->in residual (cancel)
            else if a & 0x8000_0000 != 0 { arc_flow[(a & 0x7fff_ffff) as usize] -= 1; }
            else { arc_flow[a as usize] += 1; }
            v = p;
        }
    }
    // min cut from last BFS (seen == stamp means reachable from sources)
    let mut sep = Vec::new(); let mut sa = Vec::new(); let mut sb = Vec::new();
    for i in 0..k {
        let rin = seen[2 * i] == stamp || role[i] == 1; let rout = seen[2 * i + 1] == stamp;
        if rin && !rout && role[i] == 0 { sep.push(nodes[i]); }
        else if rout || rin { sa.push(nodes[i]); } else { sb.push(nodes[i]); }
    }
    (sep, sa, sb)
}

fn nd_rec(nodes: Vec<u32>, adj_first: &[u32], adj: &[u32], x: &[f64], y: &[f64], depth: usize) -> Vec<u32> {
    let k = nodes.len();
    if k <= 64 {
        let mut v = nodes; v.sort_by_key(|&u| adj_first[u as usize + 1] - adj_first[u as usize]); return v;
    }
    if k * 2 < x.len() {                                  // a part of a big map: renumber it, so the work arrays shrink with it
        let mut back = nodes; back.sort_unstable();
        let find = |v: u32| back.binary_search(&v).ok();
        let (mut f, mut ad) = (Vec::with_capacity(k + 1), Vec::new()); f.push(0u32);
        for &u in &back {
            for &w in &adj[adj_first[u as usize] as usize..adj_first[u as usize + 1] as usize] { if let Some(j) = find(w) { ad.push(j as u32); } }
            f.push(ad.len() as u32);
        }
        let (sx, sy): (Vec<f64>, Vec<f64>) = back.iter().map(|&u| (x[u as usize], y[u as usize])).unzip();
        return nd_rec((0..k as u32).collect(), &f, &ad, &sx, &sy, depth).into_iter().map(|i| back[i as usize]).collect();
    }
    let mut loc = vec![NONE; x.len()];
    for (i, &u) in nodes.iter().enumerate() { loc[u as usize] = i as u32; }
    let dirs: [(f64, f64); 4] = [(1.0, 0.0), (0.0, 1.0), (0.7071, 0.7071), (0.7071, -0.7071)];
    let cuts: Vec<(Vec<u32>, Vec<u32>, Vec<u32>)> = if k > 20000 {
        dirs.par_iter().map(|&d| inertial_flow_cut(&nodes, &loc, adj_first, adj, x, y, d, 0.25)).collect()
    } else {
        dirs.iter().map(|&d| inertial_flow_cut(&nodes, &loc, adj_first, adj, x, y, d, 0.25)).collect()
    };
    drop(loc);
    let (sep, a, b) = cuts.into_iter().min_by(|p, q| {
        let sp = p.0.len() as f64 / (p.1.len().min(p.2.len()).max(1) as f64).sqrt();
        let sq = q.0.len() as f64 / (q.1.len().min(q.2.len()).max(1) as f64).sqrt();
        sp.partial_cmp(&sq).unwrap()
    }).unwrap();
    if a.is_empty() || b.is_empty() {
        let mut v = nodes; v.sort_by_key(|&u| adj_first[u as usize + 1] - adj_first[u as usize]); return v;
    }
    let (oa, ob) = if k > 20000 {
        rayon::join(|| nd_rec(a, adj_first, adj, x, y, depth + 1), || nd_rec(b, adj_first, adj, x, y, depth + 1))
    } else {
        (nd_rec(a, adj_first, adj, x, y, depth + 1), nd_rec(b, adj_first, adj, x, y, depth + 1))
    };
    let mut out = oa; out.extend(ob); out.extend(sep); out
}

fn nested_dissection(n: usize, adj_first: &[u32], adj: &[u32], x: &[f64], y: &[f64]) -> Vec<u32> {
    nd_rec((0..n as u32).collect(), adj_first, adj, x, y, 0)
}

fn build_topo(n: usize, tail: &[u32], head: &[u32], x: &[f64], y: &[f64], order_in: Option<Vec<u32>>) -> Topo {
    // undirected adjacency
    let mut deg = vec![0u32; n + 1];
    for (&a, &b) in tail.iter().zip(head) { if a != b { deg[a as usize] += 1; deg[b as usize] += 1; } }
    let mut first = vec![0u32; n + 1];
    for i in 0..n { first[i + 1] = first[i] + deg[i]; }
    let mut fill = first.clone();
    let mut adj = vec![0u32; first[n] as usize];
    for (&a, &b) in tail.iter().zip(head) {
        if a != b {
            adj[fill[a as usize] as usize] = b; fill[a as usize] += 1;
            adj[fill[b as usize] as usize] = a; fill[b as usize] += 1;
        }
    }
    let order = order_in.unwrap_or_else(|| nested_dissection(n, &first, &adj, x, y));
    let mut rank = vec![0u32; n];
    for (r, &v) in order.iter().enumerate() { rank[v as usize] = r as u32; }
    // contraction (chordal completion) in rank space
    let mut up: Vec<Vec<u32>> = vec![Vec::new(); n];
    for v in 0..n {
        let rv = rank[v];
        for &w in &adj[first[v] as usize..first[v + 1] as usize] {
            let rw = rank[w as usize];
            if rw > rv { up[rv as usize].push(rw); }
        }
    }
    let mut parent = vec![NONE; n];
    for r in 0..n {
        let mut list = std::mem::take(&mut up[r]);
        list.sort_unstable(); list.dedup();
        if let Some(&p) = list.first() {
            parent[r] = p;
            let rest: Vec<u32> = list[1..].to_vec();
            up[p as usize].extend(rest);
        }
        up[r] = list;
    }
    let mut first_out = vec![0u32; n + 1];
    for r in 0..n { first_out[r + 1] = first_out[r] + up[r].len() as u32; }
    let mut headv = Vec::with_capacity(first_out[n] as usize);
    let mut tailv = Vec::with_capacity(first_out[n] as usize);
    for r in 0..n { for &h in &up[r] { headv.push(h); tailv.push(r as u32); } }
    drop(up);
    let mut t = Topo { n, rank, order, first_out, head: headv, tail: tailv, parent, orig_arc: Vec::new(), in_first: Vec::new(), in_arc: Vec::new(), tasks: Vec::new(), top: Vec::new() };
    t.orig_arc = tail.iter().zip(head).map(|(&a, &b)| {
        let (ra, rb) = (t.rank[a as usize], t.rank[b as usize]);
        if ra == rb { (NONE, true) }
        else if ra < rb { (t.find(ra, rb), true) } else { (t.find(rb, ra), false) }
    }).collect();
    let mut at = vec![0u32; n + 1];
    for &h in &t.head { at[h as usize + 1] += 1; }
    for i in 0..n { at[i + 1] += at[i]; }
    t.in_first = at.clone();
    t.in_arc = vec![0; t.head.len()];
    for (a, &h) in t.head.iter().enumerate() { t.in_arc[at[h as usize] as usize] = a as u32; at[h as usize] += 1; }
    // branches of at most a 48th of the work each
    let mut work: Vec<u64> = (0..n).map(|r| { let d = (t.first_out[r + 1] - t.first_out[r]) as u64; 4 + d * d }).collect();
    for r in 0..n { if t.parent[r] != NONE { work[t.parent[r] as usize] += work[r]; } }
    let limit = (0..n).filter(|&r| t.parent[r] == NONE).map(|r| work[r]).sum::<u64>() / 48 + 1;
    let mut of = vec![NONE; n];
    let (mut room, mut open) = (0u64, NONE);            // many tiny branches share a task
    for r in (0..n).rev() {
        if work[r] > limit { t.top.push(r as u32); continue; }
        let p = t.parent[r];
        of[r] = if p != NONE && of[p as usize] != NONE { of[p as usize] } else {
            if open == NONE || room + work[r] > limit { open = t.tasks.len() as u32; room = 0; t.tasks.push(Vec::new()); }
            room += work[r]; open
        };
        t.tasks[of[r] as usize].push(r as u32);
    }
    t.top.reverse();
    for l in &mut t.tasks { l.reverse(); }
    t
}

// ---------------------------------------------------------------- metric (customized weights)
#[pyclass]
struct Metric {
    topo: Arc<Topo>,
    fw: Vec<f32>, bw: Vec<f32>,     // low->high, high->low; the middle of a shortcut is looked up again when a path needs it, which halves the memory
}

fn customize(topo: &Arc<Topo>, w: &[f32]) -> Metric {
    let m = topo.head.len();
    let (mut fw, mut bw) = (vec![INF; m], vec![INF; m]);
    for (i, &(a, fwd)) in topo.orig_arc.iter().enumerate() {
        if a == NONE { continue; }
        let a = a as usize;
        if fwd { if w[i] < fw[a] { fw[a] = w[i]; } } else if w[i] < bw[a] { bw[a] = w[i]; }
    }
    // Each node y finishes its own arcs y-z from the triangles x-y-z below it, so branches that share no node run side by side.
    struct Arcs(*mut f32, *mut f32);
    unsafe impl Sync for Arcs {}
    let out = Arcs(fw.as_mut_ptr(), bw.as_mut_ptr());
    let run = |list: &[u32], pos: &mut Vec<u32>| {
        let out = &out;
        for &y in list {
            let y = y as usize;
            let (s, e) = (topo.first_out[y] as usize, topo.first_out[y + 1] as usize);
            for a in s..e { pos[topo.head[a] as usize] = a as u32; }
            for k in topo.in_first[y] as usize..topo.in_first[y + 1] as usize {
                let i = topo.in_arc[k] as usize;
                let x = topo.tail[i];
                // SAFETY: arcs of x are final (x is below y: earlier in this list, or in a finished branch), and only y writes the arcs of y.
                unsafe {
                    let (fxy, bxy) = (*out.0.add(i), *out.1.add(i));
                    if fxy == INF && bxy == INF { continue; }
                    for j in i + 1..topo.first_out[x as usize + 1] as usize {
                        let a = pos[topo.head[j] as usize] as usize;
                        // y -> x -> z : (x,y) backward + (x,z) forward
                        let c1 = bxy + *out.0.add(j);
                        if c1 < *out.0.add(a) { *out.0.add(a) = c1; }
                        // z -> x -> y : (x,z) backward + (x,y) forward
                        let c2 = *out.1.add(j) + fxy;
                        if c2 < *out.1.add(a) { *out.1.add(a) = c2; }
                    }
                }
            }
        }
    };
    topo.tasks.par_iter().for_each_init(|| vec![0u32; topo.n], |pos, l| run(l, pos));
    run(&topo.top, &mut vec![0u32; topo.n]);
    Metric { topo: topo.clone(), fw, bw }
}

struct Buf { df: Vec<f32>, db: Vec<f32>, pf: Vec<u32>, pb: Vec<u32>, mark: Vec<u8>, touched: Vec<u32> }
impl Buf {
    fn new(n: usize) -> Self { Buf { df: vec![INF; n], db: vec![INF; n], pf: vec![NONE; n], pb: vec![NONE; n], mark: vec![0; n], touched: Vec::new() } }
    fn reset(&mut self) {
        for &v in &self.touched { let v = v as usize; self.df[v] = INF; self.db[v] = INF; self.pf[v] = NONE; self.pb[v] = NONE; self.mark[v] = 0; }
        self.touched.clear();
    }
}

impl Metric {
    /// The node below lo and hi whose two arcs give this arc its cost: the same sums as in `customize`, so they are equal to the last bit.
    /// NONE: a real turn.
    fn middle(&self, a: usize, lo: u32, hi: u32, forward: bool) -> u32 {
        let t = &self.topo;
        let (down, up, w) = if forward { (&self.bw, &self.fw, self.fw[a]) } else { (&self.fw, &self.bw, self.bw[a]) };
        for &i in &t.in_arc[t.in_first[lo as usize] as usize..t.in_first[lo as usize + 1] as usize] {
            let i = i as usize;
            if down[i] > w { continue; }
            let j = t.find(t.tail[i], hi);
            if j != NONE && down[i] + up[j as usize] == w { return t.tail[i]; }
        }
        NONE
    }

    // path y->z along cch arc a (low y, high z) forward, as rank-node sequence without the first node
    fn unpack(&self, lo: u32, hi: u32, forward: bool, out: &mut Vec<u32>) {
        let t = &self.topo;
        let a = t.find(lo, hi) as usize;
        let mid = self.middle(a, lo, hi, forward);
        if mid == NONE {
            out.push(if forward { hi } else { lo });
            return;
        }
        if forward { // lo -> mid -> hi : (mid,lo) backward then (mid,hi) forward
            self.unpack(mid, lo, false, out);
            self.unpack(mid, hi, true, out);
        } else {     // hi -> mid -> lo : (mid,hi) backward then (mid,lo) forward
            self.unpack(mid, hi, false, out);
            self.unpack(mid, lo, true, out);
        }
    }

    fn run(&self, b: &mut Buf, src: &[(u32, f32)], dst: &[(u32, f32)], want_path: bool) -> (f32, Vec<u32>) {
        let t = &self.topo;
        let mut nodes: Vec<u32> = Vec::new();
        // forward ancestors
        for &(s, off) in src {
            let mut v = t.rank[s as usize];
            if off < b.df[v as usize] { b.df[v as usize] = off; b.pf[v as usize] = NONE; }
            while v != NONE {
                if b.mark[v as usize] & 1 != 0 { break; }
                b.mark[v as usize] |= 1; if b.mark[v as usize] == 1 { b.touched.push(v); } nodes.push(v);
                v = t.parent[v as usize];
            }
        }
        for &(d, off) in dst {
            let mut v = t.rank[d as usize];
            if b.mark[v as usize] == 0 { b.touched.push(v); }
            if off < b.db[v as usize] { b.db[v as usize] = off; b.pb[v as usize] = NONE; }
            while v != NONE {
                if b.mark[v as usize] & 2 != 0 { break; }
                if b.mark[v as usize] == 0 { b.touched.push(v); }
                b.mark[v as usize] |= 2; nodes.push(v);
                v = t.parent[v as usize];
            }
        }
        nodes.sort_unstable(); nodes.dedup();
        let (mut best, mut meet) = (INF, NONE);
        for &v in &nodes {
            let vu = v as usize;
            let (s, e) = (t.first_out[vu] as usize, t.first_out[vu + 1] as usize);
            let (dfv, dbv) = (b.df[vu], b.db[vu]);
            if dfv + dbv < best { best = dfv + dbv; meet = v; }
            if dfv < INF {
                for a in s..e { let w = t.head[a] as usize; let c = dfv + self.fw[a]; if c < b.df[w] { b.df[w] = c; b.pf[w] = v; } }
            }
            if dbv < INF {
                for a in s..e { let w = t.head[a] as usize; let c = dbv + self.bw[a]; if c < b.db[w] { b.db[w] = c; b.pb[w] = v; } }
            }
        }
        let mut path = Vec::new();
        if want_path && meet != NONE {
            // forward chain: meet <- ... <- source (ranks)
            let mut chain = vec![meet]; let mut v = meet;
            while b.pf[v as usize] != NONE { v = b.pf[v as usize]; chain.push(v); }
            chain.reverse();
            let mut seq = vec![chain[0]];
            for w in chain.windows(2) { self.unpack(w[0], w[1], true, &mut seq); }
            // backward chain: meet -> ... -> target
            let mut v = meet;
            while b.pb[v as usize] != NONE { let lo = b.pb[v as usize]; self.unpack(lo, v, false, &mut seq); v = lo; }
            path = seq.into_iter().map(|r| t.order[r as usize]).collect();
        }
        b.reset();
        (best, path)
    }
}

#[pymethods]
impl Metric {
    /// query(src_ids, src_offsets, dst_ids, dst_offsets) -> (cost, path of original node ids)
    fn query(&self, py: Python<'_>, src: Vec<u32>, src_off: Vec<f32>, dst: Vec<u32>, dst_off: Vec<f32>) -> (f32, Vec<u32>) {
        py.allow_threads(|| {
            let mut b = Buf::new(self.topo.n);
            let s: Vec<(u32, f32)> = src.into_iter().zip(src_off).collect();
            let d: Vec<(u32, f32)> = dst.into_iter().zip(dst_off).collect();
            self.run(&mut b, &s, &d, true)
        })
    }

    /// PHAST one-to-all (reverse=False: cost from sources to every node; reverse=True: cost from every
    /// node to the targets). Upward elimination-tree search + one downward sweep over all arcs.
    #[pyo3(signature = (seeds, offsets, reverse=false))]
    fn one_to_all<'py>(&self, py: Python<'py>, seeds: Vec<u32>, offsets: Vec<f32>, reverse: bool) -> Bound<'py, PyArray1<f32>> {
        let out = py.allow_threads(|| {
            let t = &self.topo;
            let (up, down) = if reverse { (&self.bw, &self.fw) } else { (&self.fw, &self.bw) };
            let mut d = vec![INF; t.n];
            let mut nodes = Vec::new();
            let mut mark = vec![false; t.n];
            for (&s, &o) in seeds.iter().zip(&offsets) {
                let mut v = t.rank[s as usize];
                if o < d[v as usize] { d[v as usize] = o; }
                while v != NONE && !mark[v as usize] { mark[v as usize] = true; nodes.push(v); v = t.parent[v as usize]; }
            }
            nodes.sort_unstable();
            for &v in &nodes {
                let vu = v as usize; let dv = d[vu]; if dv == INF { continue; }
                for a in t.first_out[vu] as usize..t.first_out[vu + 1] as usize {
                    let w = t.head[a] as usize; let c = dv + up[a]; if c < d[w] { d[w] = c; }
                }
            }
            // downward sweep: highest rank first; d[v] = min(d[v], d[w] + cost(w->v)) for upward neighbours w
            for v in (0..t.n).rev() {
                let mut best = d[v];
                for a in t.first_out[v] as usize..t.first_out[v + 1] as usize {
                    let c = d[t.head[a] as usize] + down[a]; if c < best { best = c; }
                }
                d[v] = best;
            }
            let mut res = vec![INF; t.n];
            for r in 0..t.n { res[t.order[r] as usize] = d[r]; }
            res
        });
        out.into_pyarray_bound(py)
    }

    /// Parallel batch of queries: list of (src, src_off, dst, dst_off). Uses all CPU cores.
    fn query_batch(&self, py: Python<'_>, reqs: Vec<(Vec<u32>, Vec<f32>, Vec<u32>, Vec<f32>)>) -> Vec<(f32, Vec<u32>)> {
        py.allow_threads(|| {
            reqs.into_par_iter().map_init(|| Buf::new(self.topo.n), |b, (s, so, d, dof)| {
                let s: Vec<(u32, f32)> = s.into_iter().zip(so).collect();
                let d: Vec<(u32, f32)> = d.into_iter().zip(dof).collect();
                self.run(b, &s, &d, true)
            }).collect()
        })
    }
}

#[pyclass]
struct CCH { topo: Arc<Topo> }

#[pymethods]
impl CCH {
    /// CCH(n, tail, head, x, y, order=None): metric-independent preprocessing.
    #[new]
    #[pyo3(signature = (n, tail, head, x, y, order=None))]
    fn new(py: Python<'_>, n: usize, tail: PyReadonlyArray1<u32>, head: PyReadonlyArray1<u32>,
           x: PyReadonlyArray1<f64>, y: PyReadonlyArray1<f64>, order: Option<PyReadonlyArray1<u32>>) -> PyResult<Self> {
        let (t, h, xs, ys) = (tail.as_slice()?.to_vec(), head.as_slice()?.to_vec(), x.as_slice()?.to_vec(), y.as_slice()?.to_vec());
        let ord = match order { Some(o) => Some(o.as_slice()?.to_vec()), None => None };
        let topo = py.allow_threads(|| build_topo(n, &t, &h, &xs, &ys, ord));
        Ok(CCH { topo: Arc::new(topo) })
    }

    fn order<'py>(&self, py: Python<'py>) -> Bound<'py, PyArray1<u32>> { self.topo.order.clone().into_pyarray_bound(py) }
    fn num_shortcut_arcs(&self) -> usize { self.topo.head.len() }
    fn tree_height(&self) -> usize {
        let t = &self.topo; let mut best = 0;
        let mut depth = vec![0u32; t.n];
        for r in (0..t.n).rev() { let p = t.parent[r]; if p != NONE { depth[r] = depth[p as usize] + 1; best = best.max(depth[r] as usize); } }
        best
    }

    /// customize(weights per original arc, float32) -> Metric
    fn customize(&self, py: Python<'_>, w: PyReadonlyArray1<f32>) -> PyResult<Metric> {
        let w = w.as_slice()?.to_vec();
        if w.len() != self.topo.orig_arc.len() {
            return Err(pyo3::exceptions::PyValueError::new_err("weight length != number of arcs"));
        }
        let topo = self.topo.clone();
        Ok(py.allow_threads(|| customize(&topo, &w)))
    }

    /// customize many metrics in parallel (e.g. per vehicle class / selfish + marginal)
    fn customize_many(&self, py: Python<'_>, ws: Vec<PyReadonlyArray1<f32>>) -> PyResult<Vec<Metric>> {
        let ws: Vec<Vec<f32>> = ws.iter().map(|w| w.as_slice().map(|s| s.to_vec())).collect::<Result<_, _>>()?;
        let topo = self.topo.clone();
        Ok(py.allow_threads(|| ws.par_iter().map(|w| customize(&topo, w)).collect()))
    }
}

// ---------------------------------------------------------------- positions on roads
/// Road shapes -> the middle of each road (lat, lon) and points every ~25 m along it (metres north, east; the road they are on),
/// sorted by square of `cell` metres: (middles, road per point, points as 65535ths of a square from its corner, the squares that have points,
/// first point of each and the end, corner, squares per side).
/// start = first point in millionths of a degree, at = first step of each road, count = its steps, step = (north, east) steps.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn positions<'py>(py: Python<'py>, start: PyReadonlyArray1<i64>, at: PyReadonlyArray1<i64>, count: PyReadonlyArray1<i64>, step: PyReadonlyArray2<i16>, cell: f64)
    -> PyResult<(Bound<'py, PyArray1<f64>>, Bound<'py, PyArray1<i32>>, Bound<'py, PyArray1<u16>>, Bound<'py, PyArray1<i64>>, Bound<'py, PyArray1<i64>>, (f64, f64), (i64, i64))> {
    let (start, at, count, step) = (start.as_slice()?, at.as_slice()?, count.as_slice()?, step.as_slice()?);
    if start.len() != 2 * at.len() || at.len() != count.len() || at.iter().zip(count).any(|(&a, &c)| a < 0 || c < 0 || (a + c) as usize * 2 > step.len()) {
        return Err(pyo3::exceptions::PyValueError::new_err("shapes do not fit together"));
    }
    let (mid, own, xy, key, first, lo, side) = py.allow_threads(|| {
        const M: (f64, f64) = (0.111, 0.0925);          // metres in a millionth of a degree
        const PART: usize = 4096;
        let parts: Vec<(Vec<f64>, Vec<(i32, f32, f32)>)> = (0..at.len().div_ceil(PART)).into_par_iter().map(|p| {
            let (mut mid, mut out) = (Vec::with_capacity(2 * PART), Vec::with_capacity(6 * PART));
            for r in p * PART..((p + 1) * PART).min(at.len()) {
                let (mut a, mut b) = (start[2 * r], start[2 * r + 1]); let half = (count[r] + 1) / 2;
                if half == 0 { mid.extend([a as f64 / 1e6, b as f64 / 1e6]); }
                for k in 0..count[r] {
                    let i = 2 * (at[r] + k) as usize; let (dn, de) = (step[i] as i64, step[i + 1] as i64);
                    let (n, e) = (a as f64 * M.0, b as f64 * M.1); let (n1, e1) = ((a + dn) as f64 * M.0, (b + de) as f64 * M.1);
                    let c = (((n1 - n).hypot(e1 - e) / 25.0) as i64).max(1);
                    for j in 0..c { let f = j as f64 / c as f64; out.push((2 * r as i32, (n + (n1 - n) * f) as f32, (e + (e1 - e) * f) as f32)); }
                    a += dn; b += de;
                    if k + 1 == half { mid.extend([a as f64 / 1e6, b as f64 / 1e6]); }
                }
                out.push((2 * r as i32, (a as f64 * M.0) as f32, (b as f64 * M.1) as f32));
            }
            (mid, out)
        }).collect();
        let mid = parts.iter().flat_map(|p| p.0.iter().copied()).collect::<Vec<f64>>();
        let all = || parts.iter().flat_map(|p| p.1.iter());
        let (mut lo, mut hi) = ((f64::MAX, f64::MAX), (f64::MIN, f64::MIN));
        for q in all() { let (n, e) = (q.1 as f64, q.2 as f64); lo = (lo.0.min(n), lo.1.min(e)); hi = (hi.0.max(n), hi.1.max(e)); }
        let square = |v: f64, l: f64| ((v - l) / cell).floor() as i64;
        let side = if mid.is_empty() { (1, 1) } else { (square(hi.0, lo.0) + 1, square(hi.1, lo.1) + 1) };
        if mid.is_empty() { lo = (0.0, 0.0); }
        let mut at = Vec::with_capacity(parts.len()); let mut n = 0; for p in &parts { at.push(n); n += p.1.len(); }
        let mut by: Vec<(u32, u32)> = Vec::with_capacity(n);                 // (square, point): a country has fewer than 2^32 squares
        for q in all() { by.push(((square(q.1 as f64, lo.0) * side.1 + square(q.2 as f64, lo.1)) as u32, by.len() as u32)); }
        by.par_sort_unstable();
        let (mut own, mut xy, mut key, mut first) = (Vec::with_capacity(n), Vec::with_capacity(2 * n), Vec::new(), Vec::new());
        for (k, &(s, i)) in by.iter().enumerate() {
            let p = at.partition_point(|&a| a <= i as usize) - 1; let q = parts[p].1[i as usize - at[p]];
            if key.last() != Some(&(s as i64)) { key.push(s as i64); first.push(k as i64); }
            let part = |v: f32, l: f64, c: i64| (((v as f64 - l) / cell - c as f64) * 65535.0).round().clamp(0.0, 65535.0) as u16;
            own.push(q.0); xy.push(part(q.1, lo.0, s as i64 / side.1)); xy.push(part(q.2, lo.1, s as i64 % side.1));
        }
        first.push(n as i64);
        (mid, own, xy, key, first, lo, side)
    });
    Ok((mid.into_pyarray_bound(py), own.into_pyarray_bound(py), xy.into_pyarray_bound(py), key.into_pyarray_bound(py), first.into_pyarray_bound(py), lo, side))
}

/// One packed column of the map files (engine/pack.py). `size`: how many bytes it unpacks to, 0 if not known. Numbers of `item` bytes are kept
/// plane by plane; with `step` each one is the folded difference to the one before. Python for iPhone comes with an unpacker compiled
/// without optimisation, several times slower than this one.
#[pyfunction]
fn unpack<'py>(py: Python<'py>, data: &[u8], size: usize, item: usize, step: bool) -> PyResult<Bound<'py, PyArray1<u8>>> {
    Ok(py.allow_threads(|| column(data, size, item, step))?.into_pyarray_bound(py))
}

/// Many columns at once on all cores, without going back to Python in between.
#[pyfunction]
fn unpack_all<'py>(py: Python<'py>, jobs: Vec<(PyBackedBytes, usize, usize, bool)>) -> PyResult<Vec<Bound<'py, PyArray1<u8>>>> {
    let out = py.allow_threads(|| jobs.par_iter().with_max_len(8).map(|(d, size, item, step)| column(d, *size, *item, *step)).collect::<std::io::Result<Vec<_>>>())?;
    Ok(out.into_iter().map(|a| a.into_pyarray_bound(py)).collect())
}

fn column(data: &[u8], size: usize, item: usize, step: bool) -> std::io::Result<Vec<u8>> {
    if data.is_empty() { return Ok(vec![0; size]); }                                             // nothing but zeros is not written at all
    let mut raw = Vec::with_capacity(size);
    if data.starts_with(b"\xFD7zXZ\0") { XzReader::new(data, true).read_to_end(&mut raw)?; }
    else { Lzma2Reader::new(data, if size == 0 { DICT } else { size.clamp(4096, DICT as usize) as u32 }, None).read_to_end(&mut raw)?; }
    if size > 0 && raw.len() != size { return Err(std::io::Error::new(std::io::ErrorKind::InvalidData, "a column of the wrong length")); }
    Ok(match (item, step) {
        (1, false) => raw,
        (1, true) => numbers::<1>(&raw, true), (2, _) => numbers::<2>(&raw, step), (4, _) => numbers::<4>(&raw, step), _ => numbers::<8>(&raw, step),
    })
}

fn numbers<const B: usize>(raw: &[u8], step: bool) -> Vec<u8> {
    let n = raw.len() / B; let mut out = vec![0u8; n * B]; let mut sum = 0u64;
    for (i, o) in out.chunks_exact_mut(B).enumerate() {
        for k in 0..B { o[k] = raw[k * n + i]; }
        if step {
            let mut b = [0u8; 8]; b[..B].copy_from_slice(o); let v = u64::from_le_bytes(b);
            sum = sum.wrapping_add((v >> 1) ^ (v & 1).wrapping_neg()); o.copy_from_slice(&sum.to_le_bytes()[..B]);
        }
    }
    out
}

#[pymodule]
fn cch_router(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<CCH>()?;
    m.add_class::<Metric>()?;
    m.add_function(wrap_pyfunction!(positions, m)?)?;
    m.add_function(wrap_pyfunction!(unpack, m)?)?;
    m.add_function(wrap_pyfunction!(unpack_all, m)?)?;
    Ok(())
}
