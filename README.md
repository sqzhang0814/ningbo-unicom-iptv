# 宁波联通 IPTV 单播列表（GitHub 云端同步）

本仓库从公开社区上游同步**浙江联通 / 宁波联通可用的 ZTE 单播 HLS 直播源**，做过滤、去重、排序，并发布一份固定路径的 m3u8。

- 成品：`out/ningbo_unicom.m3u8`（Actions 每 30 分钟同步；**只有 m3u8 内容变化时才提交**，`out/status.json` 随同提交，避免时间戳造成空提交）
- 状态：`out/status.json`
- 上游：`sumingyd/Telecom-Shandong-IPTV-List` 的 `other/浙江联通单播.m3u`（全部 `124.90.44.40:6060`，无 AuthInfo/会话参数）
- 补充频道：杭州导视（ID `...0787`，配置在 `config/config.json` 的 `extra_channels`）
- 当前排除：
  - 法治天地（ID `...02816`，2026-12-29 家宽全量测活时 404）
  - 体育赛事1–4（ID `...02802/02804/02859/02803`）：地址各不相同且 HTTP 200，但实际播放内容均为 CCTV5（平台赛事占位回源/上游标错），2026-12-29 按用户反馈从列表剔除；若以后上游确认是独立赛事直播可再移出排除表
  - 广播频道 6 条（纯音频）按用户要求排除（2026-12-29）：浙江城市之声、浙江经济之声、浙江旅游之声、浙江新闻广播、浙江音乐调频×2（ID `...0481/0482/0483/0484/0486/0487`）

## 架构（云端仓库 + 本地 NAS）

```
sumingyd 上游 (GitHub raw)
        │ 每 30 分钟（GitHub Actions schedule）+ 手动 workflow_dispatch
        ▼
GitHub Actions（本仓库，ubuntu-latest）
  1. python scripts/sync.py 拉取上游
  2. 只允许 host 124.90.44.40:6060（过滤 IPv6 移动 OTT、101.71 旧链、其他运营商）
  3. 去 AuthInfo/version/BreakPoint，只留 virtualDomain；按频道 ID 去重
  4. 应用 config：exclude_ids/exclude_names 剔除；extra_channels 补充
  5. 按既定顺序排序，写 out/ningbo_unicom.m3u8 + out/status.json
  6. 有变化则 git commit + push
        ▼
GitHub raw 固定地址（供 NAS 拉取）：
https://raw.githubusercontent.com/sqzhang0814/ningbo-unicom-iptv/main/out/ningbo_unicom.m3u8
        ▼
（后续，本地 NAS 尚未配置）
NAS 定时拉取 raw → 原子替换本地 m3u8 → 提供固定内网 URL
        ▼
TiviMate / Televe 订阅 NAS 的内网 URL
```

**重要限制**：GitHub 托管 runner 不在浙江联通网络内，不能可靠地对 `124.90.44.40` 做播放测活（很可能 403/超时）；所以 Actions 只做结构同步/过滤/排序/发布。真正的测活由家宽（未来 NAS）完成，看似失效/新增的频道通过本仓库 `config/config.json` 的 `exclude_ids`、`exclude_names`、`extra_channels` 反馈配置。

## 附加试用列表：港台中文台（普通话/粤语）

- 文件：`out/asia_public.m3u8`（与宁波联通 98 条主列表互相独立，不影响主列表）
- raw 地址：`https://raw.githubusercontent.com/sqzhang0814/ningbo-unicom-iptv/main/out/asia_public.m3u8`
- 2026-12-31 更新：**13 条纯中文频道**（香港 2、台湾 11）；每条在家宽侧（经路由代理）做过「主清单 → variant → 首分片」验证（TS 0x47 / fMP4 styp）。
- 频道：
  - 香港：RTHK 港台电视31、ViuTV
  - 台湾：TVBS-Asia、民视新闻、东森美洲、东森超视、中天综合、三立新闻、人間衛視、原住民族電視台、CGNTV 中文、新唐人亞太台、WXTV
- 上一版 26 条里的日文台（NHK 系列、日テレNEWS、MBS、Weathernews、CGNTV Japan、QVC、Shop Channel、山形台等）、英文台（Pearl、Pet Club TV、CNA、CNA Originals、AXN Asia、KCM、Supreme Master TV、DAAI TV）以及越南语配音的 TVB Vietnam 已全部移除——按用户要求只保留普通话/粤语中文台。
- 凤凰中文/资讯：官方 `playtv-live.ifeng.com` 主列表可达但 `_tv1/_tv2` 视频变体均 404，只剩 `_audio.m3u8` 纯音频；其他公开 relay（162.19.247.76、ottcn、113.117.74.x、qspyx、laosat 等）全部超时/空响应/域名失效，因此暂未纳入（没有可用的视频源）。
- 未纳入的其他中文源：TVB News/凤凰香港/ViuTV旧链等 `cdn6.cc.cd` 分片 TLS/回源失败；TDM 澳门 TLS 失败；新加坡 Channel 8/U TLS 失败；日本没有可用的公开中文频道（CCTV 大富为日本付费频道）；FNN/Dali/MTV 等验证不通过。
- 来源：`regional-iptv`、`zhukangfeng/iptv`、`iptv-org`（hk/tw + zho + vn）、`hujingguang/ChinaIPTV`、`zilong7728/Collect-IPTV` 等公开列表；经 2026-12-31 重测筛选。
- 这是**试用快照，不参与每 30 分钟的 Actions 自动同步**；公网源失效/地区限制较频繁，仅用于试看。

## 排序规则（`scripts/sync.py`）

最终顺序（2026-12-29 用户确认）：

1. **宁波四台**（固定顺序）：宁波新闻综合 → 宁波经济生活 → 宁波都市文体 → 宁波影视剧（4 个）
2. **CCTV 非 4K**：CCTV1、CCTV2、…、CCTV5、CCTV5+、CCTV6、…、CCTV17（18 个，按数字顺序）
3. **CCTV 的 4K**：CCTV4K、CCTV16-4K（2 个）
4. **有 4K 的卫视（4K 版）**（14 个）：北京/东方/广东/深圳/江苏/山东/浙江/湖南/四川/重庆/天津/辽宁/江西/贵州卫视 4K
5. **没有 4K 的卫视（普通版）**（19 个）：安徽、兵团、东南、甘肃、广西、海南、河北、河南、黑龙江、湖北、吉林、内蒙古、宁夏、青海、山西、陕西、西藏、新疆、云南卫视
6. **其它**（27 个）：浙江省级（6）、浙江地方（含杭州导视，11）、CETV1/4、数字频道（卡酷少儿、纪实科教、金鹰卡通，3）、国际频道（CGTN×5）
7. **普通清晰度的卫视（兜底）**（14 个，最后）：就是第 4 段已列出 4K 版的那些卫视的普通版——北京/东方/广东/深圳/江苏/山东/浙江/湖南/四川/重庆/天津/辽宁/江西/贵州卫视；当 4K 不能看时用这里的普通版补充。

## 配置（`config/config.json`）

- `source_url`：主上游 raw URL（含中文路径百分号编码）
- `allowed_netlocs`：`["124.90.44.40:6060"]`
- `allowed_query_keys`：`["virtualDomain"]`（其他参数一律去掉）
- `exclude_ids` / `exclude_names`：家宽实测失效或不想收录的频道（当前：法治天地）
- `extra_channels`：上游没有但家宽实测可用的频道（当前：杭州导视）
- `ningbo_order`：前四个固定频道名
- `min_channels` / `max_channels`：安全阈值（上游抓取异常时脚本失败，不覆盖已有成品；默认 `out` 不会变）

## 手动操作

- 在 GitHub 仓库 Actions 页面选择 **Sync Ningbo Unicom IPTV playlist** → **Run workflow**
- 本地预览：`python scripts/sync.py`（需 Python 3.9+，仅标准库）
- 修改排序/增删频道：改 `config/config.json` 后 push，Actions 会自动重跑并提交 `out/`
- 订阅地址（NAS 以后拉取）：`https://raw.githubusercontent.com/sqzhang0814/ningbo-unicom-iptv/main/out/ningbo_unicom.m3u8`

## 说明

- 仅直播 HLS，不含回看/点播/EPG（列表头保留上游的 `x-tvg-url`，台标为 gh-proxy 的 sumingyd 图标）。
- 所有源来自公开社区，非官方；频道可用性依赖浙江联通来源 IP；请仅用于个人测试。
