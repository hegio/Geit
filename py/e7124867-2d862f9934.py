# -*- coding: utf-8 -*-
"""芒果4K私有站源（依赖外部 VIP token，仅限本地/私有配置使用，严禁混入公开仓）。"""

import gzip
import json
import re
import ssl
import sys
import urllib.parse
import urllib.request
import base64

try:
    import requests
    try:
        requests.packages.urllib3.disable_warnings()
    except Exception:
        pass
except Exception:
    requests = None

sys.path.append("..")
try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        def isVideoFormat(self, url):
            return False

        def manualVideoCheck(self):
            return False


DEFAULT_API_BASE = "http://103.236.73.178:6821"
API_PREFIX = "/api/index"
DEFAULT_APPID = "10008"
DEFAULT_PARSES_ID = "24"
DEFAULT_TOKEN = "08897586-86de-4879-aa8d-c84691fa4742"

MGTV_PIANKU_HOST = "https://pianku.api.mgtv.com"
MGTV_PCWEB_HOST = "https://pcweb.api.mgtv.com"
MGTV_SEARCH_HOST = "https://mobileso.bz.mgtv.com"

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
PARSER_UA = "okhttp/4.12.0"

FALLBACK_CLASSES = [
    {"type_id": "2", "type_name": "电视剧"},
    {"type_id": "3", "type_name": "电影"},
    {"type_id": "1", "type_name": "综艺"},
    {"type_id": "50", "type_name": "动漫"},
    {"type_id": "51", "type_name": "纪录片"},
]


def _s(val, default=""):
    if val is None:
        return default
    try:
        return str(val)
    except Exception:
        return default


def _clean_str(val, default=""):
    return _s(val, default).strip()


def _integer(val, default=0):
    try:
        return int(val)
    except Exception:
        return default


def _aes_cbc_decrypt(key, iv, ct):
    try:
        from Crypto.Cipher import AES
        pt = AES.new(key, AES.MODE_CBC, iv).decrypt(ct)
        pad = pt[-1]
        return pt[:-pad] if 1 <= pad <= 16 else pt
    except Exception:
        pass
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        pt = dec.update(ct) + dec.finalize()
        pad = pt[-1]
        return pt[:-pad] if 1 <= pad <= 16 else pt
    except Exception:
        return b""


def _decrypt_v2(val):
    s = _clean_str(val)
    if "~v2~" not in s:
        return s
    try:
        body = s.split("~v2~", 1)[1]
        parts = [p for p in re.sub(r"[^A-Za-z0-9+/=:]", "", body).split(":") if p]
        if len(parts) < 4:
            return s
        key = parts[1].encode("utf-8")
        iv = parts[2].encode("utf-8")
        ct = base64.b64decode(parts[3])
        pt = _aes_cbc_decrypt(key, iv, ct)
        if not pt:
            return s
        return pt.decode("utf-8", errors="replace").strip()
    except Exception:
        return s


class Spider(BaseSpider):
    def __init__(self):
        try:
            super(Spider, self).__init__()
        except Exception:
            pass
        self.api_base = DEFAULT_API_BASE
        self.token = DEFAULT_TOKEN
        self.appid = DEFAULT_APPID
        self.parses_id = DEFAULT_PARSES_ID
        self.session = self._new_session()

    def _new_session(self):
        if requests is None:
            return None
        sess = requests.Session()
        sess.trust_env = False
        sess.verify = False
        return sess

    def getName(self):
        return "芒果4K(私有)"

    def getDependence(self):
        return []

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def init(self, extend=""):
        if self.session is None and requests is not None:
            self.session = self._new_session()
        ext = _clean_str(extend)
        if not ext:
            return
        cfg = {}
        if ext.startswith("{"):
            try:
                parsed = json.loads(ext)
                if isinstance(parsed, dict):
                    cfg = parsed
            except Exception:
                cfg = {}
        else:
            try:
                qs = urllib.parse.parse_qs(ext, keep_blank_values=False)
                cfg = {k: v[0] for k, v in qs.items() if v}
            except Exception:
                cfg = {}

        base = _clean_str(cfg.get("api_base") or cfg.get("host"))
        if base.startswith("http://") or base.startswith("https://"):
            self.api_base = base.rstrip("/")
        tok = _clean_str(cfg.get("token"))
        if tok:
            self.token = tok
        aid = _clean_str(cfg.get("appid"))
        if aid:
            self.appid = aid
        pid = _clean_str(cfg.get("parsesId") or cfg.get("parses_id"))
        if pid:
            self.parses_id = pid

    def destroy(self):
        if self.session is not None:
            try:
                self.session.close()
            except Exception:
                pass
            self.session = None

    def _http_get_text(self, url, headers=None, timeout=(6, 12)):
        hdrs = {"User-Agent": DEFAULT_UA}
        if isinstance(headers, dict):
            hdrs.update(headers)
        if self.session is not None:
            try:
                resp = self.session.get(url, headers=hdrs, timeout=timeout)
                if resp.status_code == 200:
                    return resp.text
            except Exception:
                return ""
            return ""

        try:
            ctx = ssl._create_unverified_context()
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                urllib.request.HTTPSHandler(context=ctx),
            )
            req = urllib.request.Request(url, headers=hdrs)
            with opener.open(req, timeout=timeout[1]) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", errors="replace")
        except Exception:
            return ""

    def _http_get_json(self, url, headers=None, timeout=(6, 12)):
        text = self._http_get_text(url, headers=headers, timeout=timeout)
        if not text:
            return {}
        try:
            return json.loads(text)
        except Exception:
            return {}

    def homeContent(self, filter):
        return {"class": list(FALLBACK_CLASSES), "filters": {}, "list": []}

    def homeVideoContent(self):
        return self.categoryContent("2", "1", False, {})

    def categoryContent(self, tid, pg, filter, extend):
        page = max(1, _integer(pg, 1))
        channel_id = _clean_str(tid, "2") or "2"
        sort = "c2"
        if isinstance(extend, dict):
            sort = _clean_str(extend.get("sort"), "c2") or "c2"
        params = urllib.parse.urlencode(
            {
                "allowedRC": "1",
                "platform": "pcweb",
                "channelId": channel_id,
                "pn": str(page),
                "pc": "20",
                "hudong": "1",
                "_support": "10000000",
                "kind": "a1",
                "area": "a1",
                "year": "all",
                "chargeInfo": "a1",
                "sort": sort,
            }
        )
        url = f"{MGTV_PIANKU_HOST}/rider/list/pcweb/v3?{params}"
        data = self._http_get_json(url, headers={"Referer": "https://www.mgtv.com/"})
        docs = ((data.get("data") or {}).get("hitDocs")) or []
        vods = []
        for it in docs:
            if not isinstance(it, dict):
                continue
            vid = _clean_str(it.get("clipId") or it.get("playPartId"))
            if not vid:
                continue
            pic = _clean_str(it.get("img"))
            if pic.startswith("//"):
                pic = "https:" + pic
            vods.append(
                {
                    "vod_id": vid,
                    "vod_name": _clean_str(it.get("title")),
                    "vod_pic": pic,
                    "vod_remarks": _clean_str(it.get("updateInfo") or it.get("rightCorner", {}).get("text")),
                }
            )
        return {
            "list": vods,
            "page": page,
            "pagecount": page + 1 if len(vods) >= 20 else page,
            "limit": 20,
            "total": 999 if len(vods) >= 20 else len(vods),
        }

    def detailContent(self, ids):
        vid = ""
        if isinstance(ids, list) and ids:
            vid = _clean_str(ids[0])
        elif isinstance(ids, str):
            vid = _clean_str(ids)
        if not vid:
            return {"list": []}

        params = urllib.parse.urlencode(
            {
                "version": "5.5.35",
                "video_id": "",
                "collection_id": vid,
                "page": "1",
                "size": "50",
                "_support": "10000000",
            }
        )
        url = f"{MGTV_PCWEB_HOST}/episode/list?{params}"
        data = self._http_get_json(url, headers={"Referer": "https://www.mgtv.com/"})
        d = data.get("data") or {}
        info = d.get("info") or {}
        ep_list = d.get("list") or []

        episodes = []
        for ep in ep_list:
            if not isinstance(ep, dict):
                continue
            ep_id = _clean_str(ep.get("video_id"))
            if not ep_id:
                continue
            name = _clean_str(ep.get("t1") or ep.get("t2") or ep.get("title"), ep_id)
            play_url = f"https://www.mgtv.com/b/{vid}/{ep_id}.html"
            episodes.append(f"{name}${play_url}")

        pic = _clean_str(info.get("thumb"))
        if pic.startswith("//"):
            pic = "https:" + pic

        vod = {
            "vod_id": vid,
            "vod_name": _clean_str(info.get("title"), vid),
            "vod_pic": pic,
            "vod_remarks": _clean_str(info.get("desc")),
            "vod_content": _clean_str(info.get("detail", {}).get("story") if isinstance(info.get("detail"), dict) else ""),
            "vod_play_from": "芒果4K专线",
            "vod_play_url": "#".join(episodes),
        }
        return {"list": [vod]}

    def searchContent(self, key, quick, pg="1"):
        kw = _clean_str(key)
        if not kw:
            return {"list": []}
        page = max(1, _integer(pg, 1))
        params = urllib.parse.urlencode(
            {
                "q": kw,
                "pn": str(page),
                "pc": "20",
                "source": "5",
                "platform": "pcweb",
                "_support": "10000000",
            }
        )
        url = f"{MGTV_SEARCH_HOST}/msite/search/v2?{params}"
        data = self._http_get_json(url, headers={"Referer": "https://www.mgtv.com/"})
        contents = ((data.get("data") or {}).get("contents")) or []
        vods = []
        for block in contents:
            if not isinstance(block, dict):
                continue
            for it in block.get("data") or []:
                if not isinstance(it, dict):
                    continue
                vid = _clean_str(it.get("clipId") or it.get("vid"))
                if not vid:
                    continue
                pic = _clean_str(it.get("pic") or it.get("img"))
                if pic.startswith("//"):
                    pic = "https:" + pic
                vods.append(
                    {
                        "vod_id": vid,
                        "vod_name": _clean_str(it.get("title")).replace("<B>", "").replace("</B>", ""),
                        "vod_pic": pic,
                        "vod_remarks": _clean_str(it.get("desc")),
                    }
                )
        if not vods and page == 1:
            bing_q = urllib.parse.urlencode({"q": f"site:mgtv.com/b/ {kw}"})
            html = self._http_get_text(f"https://cn.bing.com/search?{bing_q}")
            cids = list(dict.fromkeys(re.findall(r"mgtv\.com/b/(\d+)/\d+\.html", html)))[:5]
            for cid in cids:
                ep_q = urllib.parse.urlencode(
                    {
                        "version": "5.5.35",
                        "video_id": "",
                        "collection_id": cid,
                        "page": "1",
                        "size": "1",
                        "_support": "10000000",
                    }
                )
                ep_data = self._http_get_json(
                    f"{MGTV_PCWEB_HOST}/episode/list?{ep_q}",
                    headers={"Referer": "https://www.mgtv.com/"},
                )
                info = (ep_data.get("data") or {}).get("info") or {}
                title = _clean_str(info.get("title"))
                if not title:
                    continue
                pic = _clean_str(info.get("thumb"))
                if pic.startswith("//"):
                    pic = "https:" + pic
                vods.append(
                    {
                        "vod_id": cid,
                        "vod_name": title,
                        "vod_pic": pic,
                        "vod_remarks": _clean_str(info.get("desc")),
                    }
                )
        return {"list": vods, "page": page}

    def searchContentPage(self, key, quick, pg):
        return self.searchContent(key, quick, pg)

    def playerContent(self, flag, id, vipFlags):
        raw_id = _clean_str(id)
        if "$" in raw_id:
            raw_id = raw_id.split("$", 1)[1].strip()
        if not raw_id:
            return {"parse": 0, "url": "", "header": {}}

        query = {
            "parsesId": self.parses_id,
            "appid": self.appid,
            "videoUrl": raw_id,
        }
        if self.token:
            query["token"] = self.token
        url = f"{self.api_base}{API_PREFIX}?{urllib.parse.urlencode(query)}"
        data = self._http_get_json(url, headers={"User-Agent": PARSER_UA}, timeout=(6, 15))
        play_url = _decrypt_v2(data.get("url"))
        if (not play_url or "~v2~" in play_url) and isinstance(data.get("data"), dict):
            play_url = _decrypt_v2(data["data"].get("url"))

        if play_url.startswith("http://") or play_url.startswith("https://"):
            return {
                "parse": 0,
                "playUrl": "",
                "url": play_url,
                "header": {"User-Agent": PARSER_UA},
            }
        return {"parse": 0, "url": "", "header": {}}

    def localProxy(self, param):
        return []
