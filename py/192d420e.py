# coding=utf-8
"""
酷狗MV  TVBox / OK影视 专用源（纯 MV 版）
作者：Doubao

2026-12-01 (v4) 歌手改成一整部"剧"：
  点歌手不再进二级列表，而是直接进详情页，他的所有 MV 就变成这部剧的
  "剧集"，一屏列全，想听哪首点哪首，不用退出再选。
  实现：字母列表里的歌手条目不再打 folder 标记，点击走 detailContent；
  详情页用 MV 搜索接口多页拼接（每页 30 条，最多 17 页 = 500 首，
  7 秒预算，抓到多少先给多少），结果缓存 30 分钟，第二次打开秒进。
  播放地址仍然点哪首才解析哪首，详情页不预取，电视端不卡。

2026-12-01 电视端"点进去全空"修复版：
  0) 【本次真正的根因】分类数据原来挂在 init() 里创建的自有属性上。
     电视端（OK影视 TV 版）进分类时不一定先走 init()，或者 init 尚未完成，
     于是 categoryContent 第一句取 self._page_cache 就 AttributeError，
     被外层 except 吞掉 -> 返回空列表；而 homeContent 不碰这些属性，
     所以"字母能显示、点进去一片空白"。
     现在全部缓存改成【类属性 + 懒加载】，进没进 init 都有数据；
     并且 categoryContent / playerContent / homeContent / searchContent
     的参数都补了默认值，电视端少传一个参数也不会 TypeError。
  1) 点歌手进不去 —— 旧 id 是 "S|名字|头像" 这种带竖线的长字符串，
     电视端转手会截断/转义。现在歌手 id = "S"+base64(名字)，MV id = "M"+哈希。
  2) 慢 —— 原来一个字母并发拉三张网页，电视端 Python 运行时是 App 共享的，
     线程/并发容易拖住整个源。改成串行 + 7 秒总预算 + 缓存 30 分钟：
     第一张网页通了就先出内容，绝不再等三张都回来。
  3) 兜底 —— 歌手 MV 严格过滤后为空时放宽成关键词结果；字母页全失败时
     给一条"点击重试"的提示条目，不再给你一个纯白页面。
  4) 播放历史 —— 旧的 "M|哈希|歌手|歌名|图" 和新的 "M哈希" 两种 id 都认。

接口（公开）：
- 歌手字母页：http://www.kugou.com/yy/singer/index/{页}-{字母}-{分类}.html
  分类：2=华语男 3=华语女 4=华语组合
- MV 搜索：http://msearchcdn.kugou.com/api/v3/search/mv
- MV 播放：http://m.kugou.com/app/i/mv.php  (cmd=100&hash=MV哈希)
"""

import base64
import gzip
import json
import re
import sys
import time
import urllib.parse
import urllib.request

try:
    import requests
except Exception:
    requests = None

# 模块级关一次告警：有些电视端不走 init()，警告会把日志刷爆
try:
    import urllib3
    urllib3.disable_warnings()
except Exception:
    pass

sys.path.append('..')
from base.spider import Spider

# 中文姓名拼音首字母只可能是这 23 个（没有 I、U、V）
LETTERS = ["A", "B", "C", "D", "E", "F", "G", "H", "J", "K",
           "L", "M", "N", "O", "P", "Q", "R", "S", "T", "W",
           "X", "Y", "Z"]

CATE_MALE, CATE_FEMALE, CATE_GROUP = 2, 3, 4      # 华语男 / 华语女 / 华语组合

# --------------------------------------------------------- 知名度优先表
# 字母页抓回来的是酷狗的默认顺序（按 id/热度混杂），看着乱。
# 这张表里每行就是"从最出名到一般"的顺序，表里的歌手会被拉到最前面，
# 表里没有的人保持接口原顺序跟在后面。想改排位，直接调这里的顺序即可。
FAME_ORDER = {
    "A": ["阿杜", "阿宝", "阿桑", "阿肆", "阿云嘎", "艾热", "艾福杰尼", "安琥", "安又琪"],
    "B": ["Beyond", "白雪", "白小白", "宝石Gem", "本兮", "白举纲", "白安", "布仁巴雅尔"],
    "C": ["陈奕迅", "蔡依林", "陈慧娴", "陈百强", "蔡琴", "崔健", "陈淑桦", "陈慧琳",
          "陈小春", "陈粒", "蔡健雅", "陈升", "陈明", "陈楚生", "陈琳", "成龙"],
    "D": ["邓丽君", "刀郎", "邓紫棋", "迪克牛仔", "动力火车", "窦唯", "大张伟",
          "丁当", "戴佩妮", "董文华", "德德玛", "大壮"],
    "E": ["二手玫瑰", "额尔古纳乐队"],
    "F": ["凤凰传奇", "费玉清", "费翔", "方大同", "范玮琪", "范晓萱", "冯提莫", "付笛声"],
    "G": ["G.E.M.邓紫棋", "郭富城", "光良", "古巨基", "高胜美", "关淑怡", "高进", "郭静", "关喆"],
    "H": ["华晨宇", "黄家驹", "韩红", "黄绮珊", "胡彦斌", "黄品源", "韩宝仪",
          "黄凯芹", "黄莺莺", "黑豹乐队", "何洁", "黄龄", "侯德健"],
    "J": ["姜育恒", "吉克隽逸", "蒋大为", "降央卓玛", "江美琪", "金志文", "金莎", "江涛"],
    "K": ["柯以敏", "邝美云"],
    "L": ["刘德华", "林俊杰", "李宗盛", "李荣浩", "梁静茹", "罗大佑", "李克勤",
          "林忆莲", "李健", "林子祥", "黎明", "刘若英", "林志炫", "梁咏琪", "李玟",
          "刘欢", "老狼", "李宇春", "罗志祥", "林宥嘉", "林志颖", "鹿晗",
          "零点乐队", "罗文", "吕方", "李娜", "龙飘飘"],
    "M": ["梅艳芳", "莫文蔚", "孟庭苇", "毛阿敏", "毛不易", "满文军", "马天宇"],
    "N": ["那英", "南征北战", "牛奶咖啡"],
    "O": ["欧阳菲菲", "欧阳娜娜"],
    "P": ["朴树", "潘玮柏", "彭羚", "潘越云", "潘美辰", "彭佳慧", "品冠", "平安"],
    "Q": ["齐秦", "曲婉婷", "齐豫", "千百惠"],
    "R": ["任贤齐", "容祖儿"],
    "S": ["孙燕姿", "苏芮", "宋祖英", "苏有朋", "孙楠", "宋冬野", "水木年华",
          "沙宝亮", "顺子", "孙悦", "孙露", "苏醒", "苏运莹"],
    "T": ["谭咏麟", "陶喆", "童安格", "腾格尔", "田震", "屠洪刚", "谭维维"],
    "W": ["王菲", "王杰", "王力宏", "伍佰", "汪峰", "五月天", "汪苏泷", "王心凌",
          "韦唯", "吴奇隆", "温兆伦", "万芳", "文章", "王铮亮", "无印良品"],
    "X": ["许巍", "薛之谦", "萧亚轩", "许嵩", "萧敬腾", "谢霆锋", "辛晓琪",
          "徐小凤", "许冠杰", "许美静", "许茹芸", "熊天平", "信乐团", "小沈阳",
          "徐佳莹", "徐良"],
    "Y": ["杨宗纬", "杨千嬅", "杨坤", "杨钰莹", "叶倩文", "杨丞琳", "于文文",
          "杨洪基", "叶启田", "殷秀梅", "尤雅", "游鸿明", "郁可唯", "庾澄庆", "羽泉"],
    "Z": ["周杰伦", "张学友", "周华健", "张惠妹", "张国荣", "张信哲", "张杰",
          "张韶涵", "张靓颖", "张宇", "张雨生", "张碧晨", "赵雷", "赵传",
          "郑智化", "郑源", "郑秀文", "张震岳", "周传雄", "张敬轩", "张镐哲",
          "张楚", "甄妮", "钟镇涛", "周深"],
}


def _fame_rank(name, letter):
    """返回该歌手在知名度表里的排位，越小越靠前；表里没有的排最后"""
    key = re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", (name or "").lower())
    if not key:
        return 9999
    for i, famous in enumerate(FAME_ORDER.get(letter) or []):
        fk = re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", famous.lower())
        if not fk:
            continue
        if fk == key:
            return i
        if len(fk) < 2:
            continue
        # 只允许"多了外文/符号"的包含关系（G.E.M.邓紫棋 -> 邓紫棋），
        # 免得"阿桑"把"阿桑旦巴"也一起提到前面
        if fk in key and not re.search(r"[\u4e00-\u9fff]", key.replace(fk, "")):
            return i
        if key in fk and not re.search(r"[\u4e00-\u9fff]", fk.replace(key, "")):
            return i
    return 9999

SINGER_HOSTS = ("http://www.kugou.com", "http://kugou.com")
SINGER_PATH = "/yy/singer/index/%d-%s-%d.html"
MV_SEARCH = "http://msearchcdn.kugou.com/api/v3/search/mv"
MV_INFO = "http://m.kugou.com/app/i/mv.php"

DEFAULT_PIC = "http://www.kugou.com/yy/static/images/default3.jpg"

QUALITY_ORDER = ["sq", "rq", "le"]
QUALITY_NAME = {"sq": "超清", "rq": "高清", "le": "流畅"}

PAGE_CACHE_TTL = 1800     # 字母页缓存 30 分钟
MV_CACHE_TTL = 1800       # 播放地址缓存 30 分钟
SINGER_TTL = 1800         # 歌手"剧集"列表缓存 30 分钟
REQ_TIMEOUT = 5           # 单次请求超时
TOTAL_BUDGET = 7          # 一个字母最多等 7 秒，拿到多少先给多少
DETAIL_PAGES = 17         # 歌手详情最多翻 17 页（接口每页 30 首，上限 500）
DETAIL_BUDGET = 7         # 歌手详情总预算，超时就先给已抓到的
SHOW_TIP = True           # 抓不到时显示一条"点击重试"，方便电视端排查

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
    "Referer": "http://www.kugou.com/",
    "Accept": "text/html,application/json,*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def _b64(text):
    """名字 -> URL 安全的短 id（去掉 = 号和竖线，电视端不会截断）"""
    raw = (text or "").strip().encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(code):
    try:
        code = (code or "").strip()
        code += "=" * (-len(code) % 4)
        return base64.urlsafe_b64decode(code.encode("ascii")).decode("utf-8", "ignore")
    except Exception:
        return ""


class Spider(Spider):

    # 全部做成类属性：不调用 init() 也能直接用（电视端就是这么挂的）
    _page_cache = {}
    _last_pages = {}
    _singer_cache = {}   # 歌手名 -> [(歌名, 哈希)], 详情页剧集
    _mv_cache = {}
    _mv_meta = {}     # mvhash -> (歌手, 歌名, 封面)

    def getName(self):
        return "酷狗MV"

    def _say(self, msg):
        """日志本身也可能在某些电视端不存在，别让打日志把流程搞崩"""
        try:
            self.log(msg)
        except Exception:
            pass

    def init(self, extend=""):
        self.extend = extend or ""
        self._say("酷狗MV 初始化完成（电视端空白修复 v3）")

    def destroy(self):
        pass

    # ------------------------------------------------------------------
    # 首页
    # ------------------------------------------------------------------
    def homeContent(self, filter=None):
        # 首页零请求：只给 23 个字母，点进去才抓歌手
        classes = [{"type_id": L, "type_name": L} for L in LETTERS]
        return {"class": classes, "filters": {}}

    def homeVideoContent(self):
        # 首页不放推荐：酷狗热门MV接口一次只回 6 条且多是外国 MV，留空更干净
        return {"list": []}

    # ------------------------------------------------------------------
    # 分类
    # ------------------------------------------------------------------
    def categoryContent(self, tid, pg="1", filter=None, ext=None):
        tid = (tid or "").strip() if isinstance(tid, str) else str(tid or "").strip()
        try:
            # 字母入口要最先判断：字母 S 也以 "S" 开头，不能当成歌手 id
            if len(tid) == 1 and tid.upper() in LETTERS:
                return self._letter_singers(tid.upper(), pg)
            if tid.startswith("S|"):
                # 兼容旧版 id：S|名字|头像
                name = tid[2:].rpartition("|")[0] or tid[2:]
                return self._singer_mvs(name.strip(), pg)
            if tid.startswith("S") and len(tid) > 1:
                # 新版 id：S + base64(名字)
                return self._singer_mvs(_unb64(tid[1:]), pg)
            if tid.startswith("M"):
                # MV 不是文件夹，不该走到这里
                return self._empty(pg)
        except Exception as e:
            self._say("分类失败 tid=%s pg=%s: %s" % (tid, pg, e))
            if SHOW_TIP:
                return self._tip(pg, "出错了：%s" % e, tid if len(tid) == 1 else "")
        return self._empty(pg)

    def _letter_singers(self, letter, pg):
        """一个字母 = 华语男 + 华语女 + 华语组合，串行抓，7 秒内拿到多少先给多少"""
        page = self._to_page(pg)
        key = (letter, page)
        hit = self._cache_get(self._page_cache, key, PAGE_CACHE_TTL)
        if hit:
            return hit

        deadline = time.time() + TOTAL_BUDGET
        items, seen, lasts = [], set(), []

        for cate in (CATE_MALE, CATE_FEMALE, CATE_GROUP):
            left = deadline - time.time()
            if items and left <= 2:
                # 已经抓到东西了，别把电视端卡死在等第三张网页上
                break
            if left <= 1:
                break
            timeout = REQ_TIMEOUT if left > REQ_TIMEOUT else max(2, left)

            last = self._last_pages.get((letter, cate))
            if last and page > last:
                continue
            html = self._singer_html(page, letter, cate, timeout)
            if not html:
                continue

            parsed_last = self._parse_last_page(html)
            if parsed_last:
                self._last_pages[(letter, cate)] = parsed_last
                if page > parsed_last:
                    continue
                lasts.append(parsed_last)

            for name, pic in self._parse_singers(html):
                if not name or name in seen:
                    continue
                seen.add(name)
                items.append({
                    "vod_id": "S" + _b64(name),
                    "vod_name": name,
                    "vod_pic": pic,
                    # 不打 folder：点歌手直接进详情页，把他的 MV 当剧集列出
                    "vod_remarks": "MV合集",
                })

        if lasts:
            pagecount = max(lasts)
        elif self._last_pages:
            pagecount = max(self._last_pages.values())
        else:
            pagecount = 1

        # 知名度高的拉到前面（表里没有的保持原顺序，稳定排序）
        if items:
            items.sort(key=lambda it: _fame_rank(it["vod_name"], letter))

        if not items:
            # 一张网页都没拿到（网络/被墙/超时），给条提示总比白屏强
            if SHOW_TIP:
                tip = self._tip(page, "「%s」歌手加载失败，点我重试" % letter, letter)
                tip["pagecount"] = page
                return tip
            return self._empty(page)

        result = {
            "list": items,
            "page": page,
            "pagecount": pagecount,
            "limit": len(items),
            "total": len(items) * pagecount,
        }
        self._cache_put(self._page_cache, key, result)
        return result

    def _singer_html(self, page, letter, cate, timeout):
        # 两个域名分这点时间，避免一个域名挂死就把整个字母拖住
        per = max(2, timeout / 2.0)
        for host in SINGER_HOSTS:
            html = self._text(host + (SINGER_PATH % (page, letter.lower(), cate)), timeout=per)
            if html and "singer/info/" in html:
                return html
        return ""

    def _singer_mvs(self, name, pg):
        """按歌手名搜 MV，优先只留本人；太少就放宽，不让页面空着"""
        name = (name or "").strip()
        page = self._to_page(pg)
        if not name:
            return self._empty(page)

        info, total = self._mv_search(name, page)

        if page == 1 and not info:
            # 名字带括号后缀（如“章昊 (AND2BLE)”）搜不到时，用简称再搜一次
            short = re.sub(r"[\(（].*$", "", name).strip()
            if short and short != name:
                info, total = self._mv_search(short, page)

        if not info:
            if SHOW_TIP:
                return self._tip(page, "「%s」暂无MV，点我重试" % name, "S" + _b64(name))
            return self._empty(page)

        items = []
        for mv in info:
            if not self._same_singer(mv.get("singername") or "", name):
                continue
            item = self._mv_item(mv)
            if item:
                items.append(item)

        if not items:
            # 兜底：过滤太狠（歌手名对不上）时，至少给该关键词的热门 MV
            for mv in info[:12]:
                item = self._mv_item(mv)
                if item:
                    items.append(item)

        pagecount = max(1, min(17, (total + 29) // 30)) if total else 1
        return {
            "list": items,
            "page": page,
            "pagecount": pagecount,
            "limit": len(items),
            "total": total or len(items),
        }

    def _mv_search(self, keyword, page):
        data = self._json(MV_SEARCH, {"keyword": keyword, "page": str(page), "pagesize": "30"})
        body = data.get("data") or {}
        info = body.get("info") or []
        try:
            total = int(body.get("total") or 0)
        except Exception:
            total = 0
        return info, total

    # ------------------------------------------------------------------
    # 详情：歌手 = 一整部"剧"，他的全部 MV 就是剧集列表
    # ------------------------------------------------------------------
    def detailContent(self, ids=None):
        if not ids:
            return {"list": []}
        vod_id = str(ids[0] or "").strip()

        # 歌手详情：进来就把他的歌全列成剧集
        if vod_id.startswith("S"):
            return self._singer_detail(vod_id)

        mvhash, singer, name, pic = self._parse_mv_id(vod_id)
        if not mvhash:
            return {"list": []}

        # 单首 MV：播放地址留给播放阶段解析，详情页零请求
        froms = [QUALITY_NAME[q] for q in QUALITY_ORDER]
        urls = ["%s$%s@%s" % (name or "MV", mvhash, q) for q in QUALITY_ORDER]

        content = "歌手：%s" % (singer or "未知")
        if name:
            content += "\nMV：%s" % name

        return {"list": [{
            "vod_id": vod_id,
            "vod_name": name or "MV",
            "vod_pic": pic,
            "vod_content": content,
            "vod_actor": singer,
            "vod_remarks": "MV",
            "vod_play_from": "$$$".join(froms),
            "vod_play_url": "$$$".join(urls),
        }]}

    def _singer_detail(self, vod_id):
        """歌手 -> 一部剧。剧集 = 该歌手能搜到的全部 MV，一屏选歌，不用来回退"""
        if vod_id.startswith("S|"):
            name = vod_id[2:].rpartition("|")[0] or vod_id[2:]
        else:
            name = _unb64(vod_id[1:])
        name = (name or "").strip()
        if not name:
            return {"list": []}

        eps = self._singer_episodes(name)

        if not eps:
            if SHOW_TIP:
                return {"list": [{
                    "vod_id": vod_id,
                    "vod_name": "「%s」MV 没抓到，返回重试" % name,
                    "vod_pic": DEFAULT_PIC,
                    "vod_content": "搜索接口这次没返回结果，返回上一页再进一次即可。",
                    "vod_remarks": "网络",
                    "vod_play_from": "提示",
                    "vod_play_url": "返回重试$0@sq",
                }]}
            return {"list": []}

        # 每首歌一行，名字$哈希@画质；点哪首才解析哪首
        lines = ["%s$%s@%s" % (self._clean(sn), mvhash, "sq") for sn, mvhash in eps]
        pic = ""
        meta = self._mv_meta.get(eps[0][1])
        if meta:
            pic = meta[2]

        content = "歌手：%s\n共 %d 首 MV，点任意一首直接播放。" % (name, len(eps))
        return {"list": [{
            "vod_id": vod_id,
            "vod_name": name,
            "vod_pic": pic or DEFAULT_PIC,
            "vod_content": content,
            "vod_actor": name,
            "vod_remarks": "%d 首MV" % len(eps),
            "vod_play_from": "酷狗MV",
            "vod_play_url": "#".join(lines),
        }]}

    def _singer_episodes(self, name):
        """歌手名 -> [(歌名, 哈希)]。每页 30 条，多页拼接，带预算和缓存"""
        hit = self._cache_get(self._singer_cache, name, SINGER_TTL)
        if hit is not None:
            return hit

        deadline = time.time() + DETAIL_BUDGET
        eps, seen, raw_seen = [], set(), set()
        raw_fallback = []

        for page in range(1, DETAIL_PAGES + 1):
            left = deadline - time.time()
            if eps and left <= 1.5:
                break          # 已经有一批了，别让电视端干等
            if left <= 1:
                break
            timeout = REQ_TIMEOUT if left > REQ_TIMEOUT else max(2, left)

            data = self._json(MV_SEARCH, {"keyword": name, "page": str(page), "pagesize": "30"},
                              timeout=timeout)
            body = data.get("data") or {}
            info = body.get("info") or []

            if page == 1 and not info:
                # 名字带括号后缀（如“章昊 (AND2BLE)”）搜不到时，用简称再搜
                short = re.sub(r"[\(（].*$", "", name).strip()
                if short and short != name:
                    data = self._json(MV_SEARCH, {"keyword": short, "page": "1",
                                                  "pagesize": "30"}, timeout=timeout)
                    info = (data.get("data") or {}).get("info") or []
            if not info:
                break

            for mv in info:
                mvhash = mv.get("hash") or ""
                song = self._clean(mv.get("filename") or mv.get("songname") or "")
                if not mvhash or song in seen:
                    continue
                # 先收集，严格过滤后如果一条都不剩就用它兜底
                if song not in raw_seen:
                    raw_seen.add(song)
                    raw_fallback.append((song, mvhash))
                if not self._same_singer(mv.get("singername") or "", name):
                    continue
                seen.add(song)
                eps.append((song, mvhash))
                meta_pic = (mv.get("imgurl") or "").replace("{size}", "400")
                meta_pic = meta_pic.replace("https://", "http://", 1)
                if len(self._mv_meta) > 4000:
                    self._mv_meta.clear()
                self._mv_meta[mvhash] = (mv.get("singername") or name, song, meta_pic)

            if len(info) < 30:
                break          # 没有下一页了

        if not eps:
            eps = raw_fallback[:30]

        # 只有抓到东西才缓存，失败的下次进来还会重试
        if eps:
            self._cache_put(self._singer_cache, name, eps)
        return eps

    @staticmethod
    def _clean(text):
        """剧集名里不能出现 $ 和 #（TVBox 的两个分隔符）"""
        t = (text or "").replace("$", "＄").replace("#", "＃").replace("|", "｜")
        t = re.sub(r"\s+", " ", t).strip()
        return t or "MV"

    def _parse_mv_id(self, vod_id):
        mvhash, singer, name, pic = "", "", "", ""
        if vod_id.startswith("M|"):
            parts = vod_id[2:].split("|")
            mvhash = parts[0] if len(parts) > 0 else ""
            singer = parts[1] if len(parts) > 1 else ""
            name = parts[2] if len(parts) > 2 else ""
            pic = parts[3] if len(parts) > 3 else ""
        elif vod_id.startswith("M"):
            mvhash = vod_id[1:]
        else:
            mvhash = vod_id          # 兼容纯哈希
        # 兜一层：万一还带着竖线分隔的旧尾巴，只取哈希
        mvhash = mvhash.strip().split("|")[0].strip()
        meta = self._mv_meta.get(mvhash)
        if meta:
            singer = singer or meta[0]
            name = name or meta[1]
            pic = pic or meta[2]
        return mvhash, singer, name, pic

    # ------------------------------------------------------------------
    # 播放
    # ------------------------------------------------------------------
    def playerContent(self, flag, id=None, vipFlags=None):
        raw = (id or "").split("$")[-1]
        if "@" in raw:
            mvhash, want = raw.split("@", 1)
        else:
            mvhash, want = raw, "sq"
        if mvhash.startswith("M|"):
            mvhash = mvhash[2:]
        elif mvhash.startswith("M"):
            mvhash = mvhash[1:]
        mvhash = mvhash.split("|")[0].strip()
        if not mvhash:
            return {"parse": 0, "url": "", "msg": "缺少MV哈希"}

        urls = self._mv_urls(mvhash)
        url = ""
        for q in [want] + QUALITY_ORDER:
            if q in urls and urls[q]:
                url = urls[q]
                break
        if not url:
            return {"parse": 0, "url": "", "msg": "该MV暂无可用播放地址"}

        return {
            "parse": 0,
            "url": url,
            "header": {
                "User-Agent": HEADERS["User-Agent"],
                "Referer": "http://www.kugou.com/",
            },
        }

    # ------------------------------------------------------------------
    # 搜索
    # ------------------------------------------------------------------
    def searchContent(self, key, quick=False, pg="1"):
        page = self._to_page(pg)
        info, total = self._mv_search(key, page)
        items = []
        for mv in info:
            item = self._mv_item(mv)
            if item:
                items.append(item)
        return {
            "list": items,
            "page": page,
            "pagecount": max(1, min(17, (total + 29) // 30)) if total else 1,
            "limit": len(items),
            "total": total or len(items),
        }

    # ------------------------------------------------------------------
    # 酷狗接口
    # ------------------------------------------------------------------
    def _mv_urls(self, mvhash):
        """取 MV 播放地址，按画质返回 {'sq':url,'rq':url,'le':url}"""
        hit = self._cache_get(self._mv_cache, mvhash, MV_CACHE_TTL)
        if hit is not None:
            return hit

        result = {}
        data = self._json(MV_INFO, {"cmd": "100", "hash": mvhash, "ismp3": "1", "ext": "mp4"})
        if data and data.get("status") == 1:
            mvdata = data.get("mvdata") or {}
            for q in QUALITY_ORDER:
                info = mvdata.get(q) or {}
                if not isinstance(info, dict):
                    continue
                url = info.get("downurl") or ""
                if not url:
                    backup = info.get("backupdownurl") or []
                    if isinstance(backup, list) and backup:
                        url = backup[0]
                    elif isinstance(backup, str):
                        url = backup
                if url:
                    # 电视端优先 http 出流
                    result[q] = url.replace("https://", "http://", 1)
        self._cache_put(self._mv_cache, mvhash, result)
        return result

    # ------------------------------------------------------------------
    # 解析工具
    # ------------------------------------------------------------------
    def _mv_item(self, mv):
        mvhash = mv.get("hash") or ""
        if not mvhash:
            return None
        name = mv.get("filename") or mv.get("songname") or "MV"
        singer = mv.get("singername") or ""
        pic = mv.get("imgurl") or ""
        if pic:
            pic = pic.replace("{size}", "400").replace("https://", "http://", 1)
        if len(self._mv_meta) > 4000:
            self._mv_meta.clear()
        self._mv_meta[mvhash] = (singer, name, pic)
        return {
            "vod_id": "M" + mvhash,
            "vod_name": name,
            "vod_pic": pic,
            "vod_remarks": singer or "MV",
        }

    def _parse_singers(self, html):
        """解析字母页的歌手条目：(姓名, 头像)"""
        start = html.find('id="list_head"')
        if start < 0:
            start = html.find('id="list1"')
        if start < 0:
            return []
        end = html.find('<div class="clear">', start)
        region = html[start:end] if end > start else html[start:]

        out, seen = [], set()
        for m in re.finditer(r'<a title="([^"]{1,40})"[^>]*?singer/info/[A-Za-z0-9]+/', region):
            name = self._unescape(m.group(1)).strip()
            if not name or name in seen:
                continue
            seen.add(name)
            tail = region[m.end(): m.end() + 400]
            nxt = tail.find("<li")
            if nxt > 0:
                tail = tail[:nxt]
            mp = re.search(r"_src='([^']+)'", tail)
            pic = mp.group(1) if mp else ""
            if pic.startswith("//"):
                pic = "http:" + pic
            pic = pic.replace("https://", "http://", 1)
            if "blank.gif" in pic:
                pic = ""
            out.append((name, pic or DEFAULT_PIC))
        return out

    def _parse_last_page(self, html):
        m = re.search(r'id="page_last_(\d+)"', html)
        if m:
            try:
                return int(m.group(1))
            except Exception:
                pass
        return 0

    @staticmethod
    def _unescape(text):
        return (text or "").replace("&amp;", "&").replace("&quot;", '"') \
                           .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">")

    @staticmethod
    def _norm_name(name):
        return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", (name or "").lower())

    def _same_singer(self, mv_singer, singer):
        a = self._norm_name(mv_singer)
        b = self._norm_name(singer)
        if not a or not b:
            return False
        return a == b or a in b or b in a

    @staticmethod
    def _to_page(pg):
        try:
            page = int(pg)
            return page if page > 0 else 1
        except Exception:
            return 1

    def _empty(self, pg):
        return {"list": [], "page": self._to_page(pg), "pagecount": 0, "limit": 0, "total": 0}

    def _tip(self, pg, text, tid=""):
        """空列表 + 一条可点的提示，避免电视端白屏看不出原因"""
        return {
            "list": [{
                "vod_id": tid or "0",
                "vod_name": text,
                "vod_pic": DEFAULT_PIC,
                "vod_remarks": "重试",
                "vod_tag": "folder",
            }],
            "page": self._to_page(pg),
            "pagecount": 1,
            "limit": 1,
            "total": 1,
        }

    @staticmethod
    def _cache_get(store, key, ttl):
        try:
            item = store.get(key)
        except Exception:
            return None
        if not item:
            return None
        value, ts = item
        if time.time() - ts > ttl:
            store.pop(key, None)
            return None
        return value

    @staticmethod
    def _cache_put(store, key, value):
        if len(store) > 300:
            store.clear()
        store[key] = (value, time.time())

    # ------------------------------------------------------------------
    # 网络（requests 优先，没有/出错就用 urllib）
    # ------------------------------------------------------------------
    def _text(self, url, params=None, timeout=REQ_TIMEOUT):
        full = url
        if params:
            qs = urllib.parse.urlencode(params)
            full = url + ("&" if "?" in url else "?") + qs

        if requests is not None:
            try:
                resp = requests.get(full, headers=HEADERS, timeout=timeout, verify=False)
                if resp.status_code == 200:
                    resp.encoding = "utf-8"
                    text = resp.text
                    if text and text.strip():
                        return text
            except Exception:
                pass

        try:
            req = urllib.request.Request(full, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if raw[:2] == b"\x1f\x8b":
                    try:
                        raw = gzip.decompress(raw)
                    except Exception:
                        pass
                return raw.decode("utf-8", "ignore")
        except Exception:
            return ""

    def _json(self, url, params=None, timeout=REQ_TIMEOUT):
        text = self._text(url, params, timeout)
        if not text:
            return {}
        try:
            return json.loads(text)
        except Exception:
            return {}

    def localProxy(self, params):
        return None
