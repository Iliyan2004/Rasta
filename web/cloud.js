// Rasta's shared server (Google Firestore), spoken to directly: no library of Google's is in the app. Carpool and Live use it.
// Each has a nameless account of its own on this phone, so that a carpool name never leads to a dot on the live map.
'use strict';
const Cloud = (() => {
  const enc = v => v === null ? {nullValue: null} : typeof v === 'string' ? {stringValue: v} : typeof v === 'boolean' ? {booleanValue: v} : Array.isArray(v) ? {arrayValue: {values: v.map(enc)}}
    : Number.isInteger(v) ? {integerValue: String(v)} : {doubleValue: v};
  const dec = f => Object.fromEntries(Object.entries(f || {}).map(([k, v]) => [k, 'integerValue' in v ? +v.integerValue : 'arrayValue' in v ? (v.arrayValue.values || []).map(x => dec({x}).x) : Object.values(v)[0]]));
  const made = {};
  return (C, slot) => made[slot] || (made[slot] = open_(C, slot));
  function open_(C, slot) {
    const docs = `projects/${C.project}/databases/(default)/documents`, root = `${C.host || 'https://firestore.googleapis.com'}/v1/${docs}`;
    let me_ = LS.get(slot, null), going = null;
    const send = async (url, body, token) => {
      const r = await fetch(url, {method: body ? 'POST' : 'GET', headers: Object.assign({}, body && {'Content-Type': 'application/json'}, token && {Authorization: 'Bearer ' + token}), body: body && JSON.stringify(body)}), j = await r.json().catch(() => ({}));
      if (!r.ok) throw Object.assign(Error((Array.isArray(j) ? j[0] : j).error?.message || r.status), {code: r.status}); return j;
    };
    // nobody signs up: every phone gets a nameless account of its own the first time
    async function login() {
      if (me_ && me_.till > Date.now() + 60e3) return me_;
      const fresh = () => send(`https://identitytoolkit.googleapis.com/v1/accounts:signUp?key=${C.key}`, {returnSecureToken: true});
      const j = me_ ? await send(`https://securetoken.googleapis.com/v1/token?key=${C.key}`, {grant_type: 'refresh_token', refresh_token: me_.refresh}).catch(e => { if (e.code === 400) return fresh(); throw e; }) : await fresh();
      const same = me_ && me_.uid === (j.user_id || j.localId) && me_.email ? {email: me_.email, name: me_.name} : {};
      me_ = {...same, token: j.id_token || j.idToken, refresh: j.refresh_token || j.refreshToken, uid: j.user_id || j.localId, till: Date.now() + 1000 * (j.expires_in || j.expiresIn)}; LS.set(slot, me_); return me_;
    }
    const who = () => going = going || login().finally(() => going = null);
    const ask = async (path, body) => send(root + path, body, (await who()).token);
    const get = path => ask('/' + path).then(d => dec(d.fields)).catch(e => { if (e.code === 404) return null; throw e; });
    const make = (path, o) => ({update: {name: `${docs}/${path}`, fields: Object.fromEntries(Object.entries(o).map(([k, v]) => [k, enc(v)]))}, currentDocument: {exists: false}});
    const change = (path, o) => Object.assign(make(path, o), {updateMask: {fieldPaths: Object.keys(o)}, currentDocument: {exists: true}});
    const drop = path => ({delete: `${docs}/${path}`}), commit = writes => ask(':commit', {writes});
    const query = async (from, filters, limit) => (await ask(':runQuery', {structuredQuery: {from: [{collectionId: from}], limit, where: {compositeFilter: {op: 'AND', filters: filters.map(([f, op, v]) => ({fieldFilter: {field: {fieldPath: f}, op, value: enc(v)}}))}}}}))
      .filter(x => x.document).map(x => Object.assign(dec(x.document.fields), {id: x.document.name.split('/').pop()}));
    // numbers that many phones add to without knowing each other
    const add = (path, o) => ({update: {name: `${docs}/${path}`, fields: {}}, updateMask: {fieldPaths: []}, updateTransforms: Object.entries(o).map(([k, v]) => ({fieldPath: k, increment: {integerValue: String(v)}}))});
    const put = (path, o) => { const w = make(path, o); delete w.currentDocument; return w; };
    // a new nameless account from the next request on; the old one is removed from the server
    const renew = async strict => { const old = me_; if (!strict) { me_ = null; LS.set(slot, null); } if (old) await send(`https://identitytoolkit.googleapis.com/v1/accounts:delete?key=${C.key}`, {idToken: old.token}).catch(e => { if (strict) throw e; }); if (strict) part(); };
    // signing in with Google: the nameless account becomes the person's own, with everything in it; on a second phone, the account they already have.
    // stay: a ride belongs to the account of this phone, so don't switch to another one now
    async function join(proof, stay) {
      const old = await who(), ask = own => send(`https://identitytoolkit.googleapis.com/v1/accounts:signInWithIdp?key=${C.key}`, Object.assign({postBody: `id_token=${encodeURIComponent(proof)}&providerId=google.com`, requestUri: 'http://localhost', returnSecureToken: true}, own && {idToken: old.token}));
      let j = await ask(true).catch(e => { if (!/ALREADY_LINKED|EMAIL_EXISTS/.test(e.message)) throw e; if (stay) throw Object.assign(Error('ride'), {ride: true}); return null; });
      if (!j || !j.idToken) { j = await ask(false); if (!old.email && old.uid !== j.localId) send(`https://identitytoolkit.googleapis.com/v1/accounts:delete?key=${C.key}`, {idToken: old.token}).catch(() => {}); }
      me_ = {token: j.idToken, refresh: j.refreshToken, uid: j.localId, till: Date.now() + 1000 * j.expiresIn, email: j.email, name: j.firstName || (j.displayName || '').split(' ')[0]}; LS.set(slot, me_); return me_;
    }
    const part = () => { me_ = null; LS.set(slot, null); };                       // signing out: a nameless account again from the next request on
    return {who, get, make, change, drop, commit, query, add, put, renew, join, part, get person() { return me_ && me_.email ? me_ : null; }};
  }
})();
