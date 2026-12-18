#!/usr/bin/env python3
"""Local GitHub-backed PDF library admin. Run: python admin.py"""
import base64, json, os, re, threading, tempfile
import urllib.request, urllib.error, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone

HOST = "127.0.0.1"
PORT = 8765
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "admin_config.json")  # always next to admin.py
MAX_PDF_BYTES = 25 * 1024 * 1024
LOCK = threading.Lock()  # one write operation at a time (prevents GitHub sha conflicts)
ALLOWED_HOSTS = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}

ADMIN_HTML = r"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PDF Library Admin</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0b1020;color:#f4f7ff;font:15px/1.5 system-ui,Arial}.wrap{max-width:950px;margin:auto;padding:22px 15px 60px}h1{margin:8px 0}h2{font-size:19px}.muted{color:#aab6ce}.panel{background:#141c30;border:1px solid #2b3854;border-radius:16px;padding:18px;margin:16px 0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}label{display:block;font-size:13px;color:#b9c5dc;margin:9px 0 5px}input,textarea,select{width:100%;background:#0e1729;color:#fff;border:1px solid #34425f;border-radius:10px;padding:11px;font:inherit}textarea{min-height:75px}button{background:#9aaaff;color:#10162b;border:0;border-radius:10px;padding:11px 15px;font:inherit;font-weight:750;cursor:pointer;margin:5px 5px 0 0}button:disabled{opacity:.5;cursor:wait}button.alt{background:#25334f;color:#fff;border:1px solid #3a4968}button.danger{background:#6e2938;color:#fff}.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.row>*{flex:1}.doc{padding:13px 0;border-bottom:1px solid #2b3854;display:flex;justify-content:space-between;gap:12px;align-items:center}.doc:last-child{border:0}.status{padding:10px 13px;border-radius:10px;background:#1b2942;color:#dbe3ff;margin:12px 0;white-space:pre-wrap;position:sticky;bottom:10px;border:1px solid #34425f}.status.err{background:#3a1b25;border-color:#8a3346}.small{font-size:12px;color:#98a8c4}.hidden{display:none}.top{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap}
</style></head><body><main class="wrap"><div class="top"><div><div class="muted">LOCAL CONTROL PANEL</div><h1>PDF Library Admin</h1></div><span class="small">127.0.0.1:8765</span></div>
<div class="panel"><h2>GitHub connection</h2><div class="grid"><div><label>GitHub owner / username</label><input id="owner" placeholder="your-username"></div><div><label>Repository name</label><input id="repo" placeholder="pdf-library"></div><div><label>Branch</label><input id="branch" value="main"></div><div><label>PDF folder</label><input id="folder" value="pdfs"></div></div><label>Fine-grained GitHub Personal Access Token</label><input id="token" type="password" autocomplete="new-password" placeholder="Paste token (stored only in local admin_config.json)"><p class="small">Use a fine-grained token restricted to this repository with Contents: Read and write. Never put this token in index.html or commit admin_config.json.</p><button id="save">Save settings</button><button class="alt" id="test">Test GitHub connection</button></div>
<div class="panel"><h2>Upload a PDF</h2><label>PDF file</label><input id="file" type="file" accept="application/pdf,.pdf"><div class="grid"><div><label>Title</label><input id="title" placeholder="e.g. Science Chapter 5"></div><div><label>Category</label><input id="category" placeholder="e.g. Science"></div></div><label>Description</label><textarea id="description" placeholder="Short description"></textarea><p class="small">For reliability, this admin supports PDFs up to 25 MB per file through the GitHub Contents API.</p><button id="upload">Upload PDF to GitHub</button></div>
<div class="panel"><h2>Manage PDFs</h2><div class="row"><input id="filter" placeholder="Search uploaded PDFs"><button class="alt" id="refresh">Refresh</button></div><div id="docs" class="muted">Connect to GitHub to load documents.</div></div>
<div class="panel"><h2>Credits and donations</h2><label>Credits text</label><input id="creditText" value="Made by md developer" placeholder="Made by md developer"><label>Footer text</label><input id="footerCredit" placeholder="PDF Library"><label>Credit / social links (one per line: Label | https://example.com)</label><textarea id="creditLinks" placeholder="Website | https://example.com&#10;Instagram | https://instagram.com/yourpage"></textarea><label>UPI ID (example: name@upi)</label><input id="upiId" placeholder="yourname@upi"><label>UPI payee name</label><input id="payeeName" placeholder="md developer"><label>UPI payment note</label><input id="upiNote" value="Support PDF Library"><label>Donation section</label><select id="donationEnabled"><option value="true">Show donation QR</option><option value="false">Hide donation section</option></select><p class="small">The public website generates a UPI QR code from your UPI ID. Save your GitHub settings first, then publish.</p><button id="saveSite">Publish credits settings</button></div>
<div class="status" id="status">Ready. Save your GitHub settings to begin.</div>
<p class="small">Keep this server bound to 127.0.0.1. Do not expose it publicly or share admin_config.json.</p></main>
<script>
const $=s=>document.querySelector(s);let docs=[];
function setStatus(s,err){const e=$('#status');e.textContent=s;e.classList.toggle('err',!!err)}
async function api(path,body){
  let r=await fetch('/api/'+path,{method:body!==undefined?'POST':'GET',headers:body!==undefined?{'Content-Type':'application/json'}:{},body:body!==undefined?JSON.stringify(body):undefined});
  let j;try{j=await r.json()}catch(e){throw Error('Server returned an invalid response ('+r.status+')')}
  if(!r.ok||j.error)throw Error(j.error||r.statusText);return j}
async function busy(btn,fn){btn.disabled=true;try{await fn()}catch(e){setStatus(e.message,true)}finally{btn.disabled=false}}
async function loadSettings(){try{let c=await api('config');
  ['owner','repo','branch','folder','creditText','footerCredit'].forEach(k=>{if(c[k])$('#'+k).value=c[k]});
  $('#donationEnabled').value=String(c.donationEnabled!==false);
  ['upiId','payeeName','upiNote'].forEach(k=>{if(c[k])$('#'+k).value=c[k]});
  $('#creditLinks').value=(c.creditLinks||[]).map(a=>a.label+' | '+a.url).join('\n');
  if(c.hasToken){$('#token').placeholder='Token saved - leave blank to keep it';setStatus('Settings loaded. Token is saved.')}
  return c.hasToken}catch(e){setStatus(e.message,true);return false}}
$('#save').onclick=e=>busy(e.target,async()=>{
  await api('settings',{owner:$('#owner').value.trim(),repo:$('#repo').value.trim(),branch:$('#branch').value.trim()||'main',folder:$('#folder').value.trim().replace(/^\/+|\/+$/g,'')||'pdfs',token:$('#token').value.trim()});
  $('#token').value='';$('#token').placeholder='Token saved - leave blank to keep it';setStatus('Settings saved locally.');await refresh(true)});
$('#test').onclick=e=>busy(e.target,async()=>{setStatus('Testing...');let r=await api('test',{});setStatus(r.message)});
$('#upload').onclick=e=>busy(e.target,async()=>{
  let f=$('#file').files[0];if(!f){setStatus('Choose a PDF first.',true);return}
  if(f.type!=='application/pdf'&&!f.name.toLowerCase().endsWith('.pdf')){setStatus('Only PDF files are allowed.',true);return}
  if(f.size>25*1024*1024){setStatus('This file is larger than 25 MB.',true);return}
  let title=$('#title').value.trim()||f.name.replace(/\.pdf$/i,'');
  setStatus('Uploading PDF... please keep this page open.');
  let data=await new Promise((res,rej)=>{let rd=new FileReader();rd.onload=()=>res(String(rd.result).split(',')[1]||'');rd.onerror=()=>rej(Error('Could not read the file'));rd.readAsDataURL(f)});
  await api('upload',{filename:f.name,title,category:$('#category').value.trim()||'Uncategorized',description:$('#description').value.trim(),data});
  setStatus('PDF uploaded and library metadata updated.');$('#file').value='';$('#title').value='';$('#description').value='';await refresh(true)});
async function refresh(quiet){try{let r=await api('list');docs=r.documents||[];render();if(!quiet)setStatus('Loaded '+docs.length+' PDF(s).')}catch(e){if(!quiet)setStatus(e.message,true)}}
function esc(s=''){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function render(){let q=$('#filter').value.toLowerCase();let arr=docs.filter(d=>((d.title||'')+' '+(d.category||'')+' '+(d.description||'')).toLowerCase().includes(q));
  $('#docs').innerHTML=arr.length?arr.map(d=>`<div class="doc"><div><b>${esc(d.title)}</b><div class="small">${esc(d.category||'Uncategorized')} · ${esc(d.path||'')}</div></div><div><button class="alt" data-edit="${esc(d.id)}">Edit</button><button class="danger" data-del="${esc(d.id)}">Delete</button></div></div>`).join(''):'No PDFs found.';
  document.querySelectorAll('[data-edit]').forEach(b=>b.onclick=()=>edit(b.dataset.edit));document.querySelectorAll('[data-del]').forEach(b=>b.onclick=()=>del(b.dataset.del))}
async function edit(id){let d=docs.find(x=>x.id===id);if(!d)return;let title=prompt('PDF title:',d.title);if(title===null)return;let category=prompt('Category:',d.category||'Uncategorized');if(category===null)return;let description=prompt('Description:',d.description||'');if(description===null)return;try{await api('edit',{id,title,category,description});setStatus('PDF details updated.');await refresh(true)}catch(e){setStatus(e.message,true)}}
async function del(id){let d=docs.find(x=>x.id===id);if(!d||!confirm('Delete "'+d.title+'" from GitHub? This cannot be undone.'))return;try{setStatus('Deleting...');await api('delete',{id});setStatus('PDF deleted.');await refresh(true)}catch(e){setStatus(e.message,true)}}
$('#filter').oninput=render;$('#refresh').onclick=()=>refresh(false);
$('#saveSite').onclick=e=>busy(e.target,async()=>{
  let links=$('#creditLinks').value.split(/\r?\n/).map(line=>{let i=line.indexOf('|');return i<0?null:{label:line.slice(0,i).trim(),url:line.slice(i+1).trim()}}).filter(a=>a&&a.label&&/^https?:\/\//i.test(a.url));
  setStatus('Publishing...');
  await api('siteconfig',{creditText:$('#creditText').value||'Made by md developer',footerCredit:$('#footerCredit').value||'Made by md developer',creditLinks:links,upiId:$('#upiId').value.trim(),payeeName:$('#payeeName').value.trim(),upiNote:$('#upiNote').value.trim(),donationEnabled:$('#donationEnabled').value==='true'});
  setStatus('Credits settings published.')});
loadSettings().then(has=>{if(has)refresh(true)});
</script></body></html>"""


# ---------------------------------------------------------------- config
def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(c):
    # Atomic write so a crash never leaves a half-written config.
    fd, tmp = tempfile.mkstemp(dir=BASE_DIR, prefix=".admin_config_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(c, f, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, CONFIG_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def settings():
    c = load_config()
    for k in ("owner", "repo", "branch", "folder", "token"):
        if not str(c.get(k, "")).strip():
            raise ValueError("Missing GitHub setting: " + k + ". Fill in the GitHub connection panel and press Save settings.")
    for k in ("owner", "repo", "branch", "token"):
        c[k] = str(c[k]).strip()
    c["folder"] = str(c["folder"]).strip().strip("/")
    return c


# ---------------------------------------------------------------- GitHub
class GitHubError(RuntimeError):
    def __init__(self, code, msg):
        super().__init__("GitHub API {}: {}".format(code, msg))
        self.code = code


def gh_request(method, url, payload=None):
    c = settings()
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {
        "Authorization": "Bearer " + c["token"],
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Local-PDF-Library-Admin",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return json.loads(raw.decode()) if raw else {}
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")
        try:
            msg = json.loads(msg).get("message", msg)
        except Exception:
            pass
        if e.code in (401, 403):
            msg += " (check the token is valid, not expired, and has Contents: Read and write on this repository)"
        elif e.code == 404:
            msg += " (check owner, repo and branch spelling; private repos also need the token to include this repository)"
        raise GitHubError(e.code, msg)
    except urllib.error.URLError as e:
        raise RuntimeError("Network error: " + str(e.reason))


def repo_url(suffix=""):
    c = settings()
    return "https://api.github.com/repos/{}/{}{}".format(
        urllib.parse.quote(c["owner"]), urllib.parse.quote(c["repo"]), suffix)


def gh(method, path, payload=None):
    """Contents API call. GET always reads from the configured branch."""
    c = settings()
    url = repo_url("/contents/" + urllib.parse.quote(path.lstrip("/")))
    if method == "GET":
        url += "?ref=" + urllib.parse.quote(c["branch"])
    return gh_request(method, url, payload)


def get_file(path):
    result = gh("GET", path)
    if isinstance(result, list):
        raise RuntimeError(path + " is a folder, not a file")
    if result.get("encoding") == "base64" and result.get("content"):
        return result, base64.b64decode(result["content"])
    # Files over 1 MB come back without content; fetch the blob instead.
    blob = gh_request("GET", repo_url("/git/blobs/" + result["sha"]))
    return result, base64.b64decode(blob.get("content", ""))


def read_json(path, default):
    try:
        obj, raw = get_file(path)
        return json.loads(raw.decode("utf-8")), obj.get("sha")
    except GitHubError as e:
        if e.code == 404:
            return default, None
        raise


def put_file(path, content_bytes, message, sha=None):
    payload = {"message": message, "content": base64.b64encode(content_bytes).decode(),
               "branch": settings()["branch"]}
    if sha:
        payload["sha"] = sha
    return gh("PUT", path, payload)


def lib_path(): return "library.json"
def site_path(): return "site-config.json"
def docs_path(): return settings()["folder"].strip("/") + "/"


def load_docs():
    data, sha = read_json(lib_path(), {"documents": []})
    if isinstance(data, list):
        return data, sha
    return data.get("documents", []), sha


def save_docs(docs, sha):
    raw = json.dumps({"documents": docs}, ensure_ascii=False, indent=2).encode("utf-8")
    put_file(lib_path(), raw, "Update PDF library metadata", sha)


def slug(s):
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", s.lower()).strip("-")
    return s[:65] or "document"


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, obj, status=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def guard(self, post=False):
        """Block other websites / DNS-rebinding from driving this local admin."""
        if self.headers.get("Host", "") not in ALLOWED_HOSTS:
            raise PermissionError("Open the admin at http://127.0.0.1:%d" % PORT)
        origin = self.headers.get("Origin")
        if origin and origin.split("://", 1)[-1] not in ALLOWED_HOSTS:
            raise PermissionError("Cross-site request blocked.")
        if post and not self.headers.get("Content-Type", "").startswith("application/json"):
            raise PermissionError("Content-Type must be application/json.")

    def body(self):
        n = int(self.headers.get("Content-Length", "0") or 0)
        if n > MAX_PDF_BYTES * 1.5 + 2_000_000:
            raise ValueError("Request too large.")
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def do_GET(self):
        try:
            self.guard()
            path = self.path.split("?", 1)[0]
            if path == "/":
                b = ADMIN_HTML.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(b)
                return
            if path == "/api/config":
                c = load_config()
                out = {k: c.get(k, "") for k in ("owner", "repo", "branch", "folder", "creditText",
                                                  "footerCredit", "upiId", "payeeName", "upiNote")}
                out["creditLinks"] = c.get("creditLinks") or []
                out["donationEnabled"] = c.get("donationEnabled", True)
                out["hasToken"] = bool(c.get("token"))
                self.send_json(out)
                return
            if path == "/api/list":
                with LOCK:
                    docs, _ = load_docs()
                self.send_json({"documents": docs})
                return
            self.send_json({"error": "Not found"}, 404)
        except PermissionError as e:
            self.send_json({"error": str(e)}, 403)
        except Exception as e:
            self.send_json({"error": str(e)}, 400)

    def do_POST(self):
        try:
            self.guard(post=True)
            x = self.body()
            with LOCK:
                self.route_post(x)
        except PermissionError as e:
            self.send_json({"error": str(e)}, 403)
        except Exception as e:
            self.send_json({"error": str(e)}, 400)

    def route_post(self, x):
        p = self.path.split("?", 1)[0]
        if p == "/api/settings":
            c = load_config()
            for k in ("owner", "repo", "branch", "folder"):
                v = x.get(k)
                if isinstance(v, str) and v.strip():
                    c[k] = v.strip()
            if isinstance(x.get("token"), str) and x["token"].strip():
                c["token"] = x["token"].strip()
            c.setdefault("branch", "main")
            c.setdefault("folder", "pdfs")
            c["folder"] = c["folder"].strip("/") or "pdfs"
            if not all(c.get(k) for k in ("owner", "repo", "branch", "folder", "token")):
                raise ValueError("Owner, repository, branch, folder and token are all required.")
            save_config(c)
            self.send_json({"ok": True})
            return
        if p == "/api/test":
            c = settings()
            repo = gh_request("GET", repo_url())
            gh_request("GET", repo_url("/branches/" + urllib.parse.quote(c["branch"], safe="")))
            perms = repo.get("permissions") or {}
            warn = "" if perms.get("push", True) else "\nWARNING: this token cannot write to the repository."
            self.send_json({"message": "Connected to {} (default branch: {}). Branch '{}' exists.{}".format(
                repo["full_name"], repo["default_branch"], c["branch"], warn)})
            return
        if p == "/api/upload":
            filename = os.path.basename(str(x.get("filename", "document.pdf")).replace("\\", "/"))
            if not filename.lower().endswith(".pdf"):
                raise ValueError("Only PDF files are accepted.")
            raw = base64.b64decode(x.get("data", ""), validate=True)
            if len(raw) > MAX_PDF_BYTES:
                raise ValueError("PDF exceeds the 25 MB limit.")
            if not raw.startswith(b"%PDF-"):
                raise ValueError("The selected file does not appear to be a valid PDF.")
            docs, sha = load_docs()
            base = slug(filename[:-4])
            ident, n = base, 2
            while any(d.get("id") == ident for d in docs):
                ident = base + "-" + str(n)
                n += 1
            path = docs_path() + ident + ".pdf"
            existing_sha = None
            try:
                existing_sha = gh("GET", path).get("sha")
            except GitHubError as e:
                if e.code != 404:
                    raise
            put_file(path, raw, "Upload PDF: " + ident + ".pdf", existing_sha)
            d = {"id": ident, "title": x.get("title") or filename[:-4],
                 "description": x.get("description", ""), "category": x.get("category") or "Uncategorized",
                 "path": path, "uploadedAt": datetime.now(timezone.utc).strftime("%Y-%m-%d")}
            docs.insert(0, d)
            try:
                save_docs(docs, sha)
            except Exception:
                try:  # roll back the orphaned PDF
                    o = gh("GET", path)
                    gh("DELETE", path, {"message": "Rollback upload: " + ident, "sha": o["sha"],
                                        "branch": settings()["branch"]})
                except Exception:
                    pass
                raise
            self.send_json({"ok": True, "document": d})
            return
        if p == "/api/edit":
            docs, sha = load_docs()
            found = False
            for d in docs:
                if d.get("id") == x.get("id"):
                    for k in ("title", "category", "description"):
                        if k in x:
                            d[k] = x[k]
                    found = True
                    break
            if not found:
                raise ValueError("PDF not found.")
            save_docs(docs, sha)
            self.send_json({"ok": True})
            return
        if p == "/api/delete":
            docs, sha = load_docs()
            d = next((a for a in docs if a.get("id") == x.get("id")), None)
            if not d:
                raise ValueError("PDF not found.")
            try:
                obj = gh("GET", d["path"])
                gh("DELETE", d["path"], {"message": "Delete PDF: " + d["id"], "sha": obj["sha"],
                                         "branch": settings()["branch"]})
            except GitHubError as e:
                if e.code != 404:  # already gone from GitHub: just clean the list
                    raise
            docs = [a for a in docs if a.get("id") != d["id"]]
            save_docs(docs, sha)
            self.send_json({"ok": True})
            return
        if p == "/api/siteconfig":
            keys = ("creditText", "footerCredit", "creditLinks", "upiId", "payeeName", "upiNote", "donationEnabled")
            c = load_config()
            for k in keys:
                c[k] = x.get(k, c.get(k))
            upi = (c.get("upiId") or "").strip()
            if upi and not re.fullmatch(r"[\w.\-]{2,256}@[a-zA-Z][\w.\-]{1,64}", upi):
                raise ValueError("UPI ID looks invalid. Expected something like name@upi.")
            settings()  # fail early if GitHub settings are missing
            data, sha = read_json(site_path(), {})
            if not isinstance(data, dict):
                data = {}
            data.update({k: c.get(k) for k in keys})
            put_file(site_path(), json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"),
                     "Update library credits and donation settings", sha)
            save_config(c)
            self.send_json({"ok": True})
            return
        self.send_json({"error": "Not found"}, 404)


if __name__ == "__main__":
    print("PDF Library Admin running at http://127.0.0.1:{}".format(PORT))
    print("Config file: " + CONFIG_FILE)
    print("Keep this terminal session running. Press Ctrl+C to stop.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
