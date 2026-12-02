# 得言 Deyan · 英语学习空间

得言提供面向运营者的管理后台和面向初高中学生、家长和老师的学习端。两端使用独立会话，共用 Flask、Jinja2 和 MySQL `deyan`。初中课程涵盖七至九年级，高中分为真题模拟、专项题库。

## 启动

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe tools/setup_local.py
```

在 `instance/deyan.ini` 中设置 MySQL 地址、用户和密码，数据库名保持 `deyan`。随后执行：

```powershell
.venv/Scripts/python.exe tools/init_database.py
.venv/Scripts/python.exe run_web.py
```

本站首页位于 http://127.0.0.1:9004 。也可用 `deploy/start.ps1 -OpenBrowser` 启动、`deploy/stop.ps1` 停止。本机已有的 `.tools/python/python.exe` 可以代替以上 Python 路径。

`init_database.py` 创建 `deyan` 库、得言数据表并导入课程，要求 MySQL 账号具有建库权限。库已由管理员建立时，用 `python -m flask --app app:create_app init-db` 初始化表和首批课程。SQL 建库入口为 `deploy/sql/create_deyan.sql`。重复初始化时会跳过已有课程，保留编辑和下架状态。已有表的列结构变更需要独立迁移。

## 学习端登录

学习端在 `/login` 支持邮箱或手机号加密码。用户可以在学习身份设置中补充另一个登录名，继续使用同一份课程记录。手机号作为登录名使用，注册与登录均无需短信。原邮箱账号和运营账号沿用现有密码。

「个人资料」可以修改昵称、用户名、简介和头像。未选择头像时显示统一默认头像，也可以选择 10 款内置卡通头像或上传最大 1 MB 的 PNG、JPEG、WEBP 图片。既有实例先执行 `python -m flask --app app:create_app init-personal-profiles` 增建资料表，再重启服务。新安装由 `init-db` 建表。

在既有 MySQL `deyan` 实例部署本次更新时，先执行 `python -m flask --app app:create_app upgrade-login`，然后重启服务。升级保留原学习账号的 ID、密码摘要和作答，可重复执行。新安装由 `init-db` 建立完整表结构。

题库搜索热词与 OSS 封面要求既有实例先执行 `python -m flask --app app:create_app init-catalog-data`。要生成或更新题型插画，安装 `requirements-oss.txt`，设置 `DEYAN_OSS_BUCKET`、`DEYAN_OSS_REGION`、`DEYAN_OSS_URL`（浏览器可直接读图的 HTTPS 域名），按需设置 `DEYAN_OSS_ENDPOINT`、`DEYAN_OSS_ROOT`，随后运行 `python -m flask --app app:create_app sync-topic-covers --ask-credentials`。凭证也可由官方 SDK 从环境变量读取。命令只在内存生成 PNG，也只把已验证可公开读取的对象地址写进数据库。学习端不需要访问密钥，新生成的专项按题型自动复用已有插画库。

校园插画合集可通过 `sync-topic-covers --ask-credentials --sheet <名称>=<横版图集路径>` 更新。分别提供 `reading`、`reading_b`、`matching`、`cloze_grammar`、`listening`、`writing` 六张 4×4 图集，以及 `short_writing` 一张 2×2 图集。命令在内存裁切并核对 100 张 WebP，OSS 读回验证通过后才更新数据库记录，项目不保存图集或裁切文件。原有 `--atlas` 仍支持导入 3×3 旧版图集作为回退素材。

`python -m flask --app app:create_app upgrade-archive-exercises` 可预览已有归档卷与专项的逐题作答升级，`--course` 可限定原卷 ID，`--apply` 发布新版本。历史答卷继续引用旧版本，识别不全的章节仍按原卷作答，不据此录入标准答案。

公众号服务器地址为 `https://wenhao.ciyouji.cn/auth/wechat/callback`。在运行得言的服务器上，填写 `instance/deyan.ini` 的 `[WECHAT]` 段中的 `app_id`、`token`、`encoding_aes_key`，设置 `callback_enabled = true` 并重启得言。接口支持 GET 地址校验和安全模式下的 XML 事件推送。

将 [回调反向代理配置](deploy/wechat-callback.nginx.conf) 加入该域名已有的 HTTPS `server`。其中 `127.0.0.1:9004` 适用于 Nginx 与得言运行在同一台服务器的部署。分开部署时，填写 Nginx 可达的得言后端地址。通过 `nginx -t` 后重载，再在微信后台填写上述 URL、相同的 Token 和 EncodingAESKey，消息加解密选择安全模式。微信提交带签名的校验请求时，接口以纯文本返回挑战值。

扫码登录单独使用 `enabled = true`，同时需要 `app_secret`、服务号的带参二维码权限和微信 API 出口 IP 白名单。首次扫码由用户在微信中确认关注，随后可创建学习身份或关联已有账号。[微信带参二维码](https://developers.weixin.qq.com/doc/service/api/qrcode/qrcodes/api_createqrcode.html) · [微信事件推送](https://developers.weixin.qq.com/doc/service/guide/product/message/Receiving_event_pushes.html)

## 两端入口

学习端的 `/learn/banks/papers` 和 `/learn/banks/specials` 分别提供整卷和专项。专项由运营者在管理后台上传。登录用户可在「得 · 学习 → 我的题库」上传个人试卷，支持 PDF、DOCX、UTF-8 TXT 与可选的 MP3 音频，搭配在线答题卡。新上传默认自用。公开后学习用户可以打开题目、下载原件，在评论区打分、选择标签、点赞与回复。答题者可分享或撤回自己的完整答卷。改回自用后，其他用户无法访问原件或评论，之前公开的答卷也会撤回。

每位学习者在同一个课程包只能发表一条评论。题目难度可选一项，学习感受可从通用与当前题型标签中选最多两项。分类栏按现有标签统计，旧评论标签仍可筛选。评论发表后不可编辑，作者可以删除，点赞和回复会一并删除。已有数据库在启用评论点赞和回复前，运行 `python -m flask --app app:create_app init-review-interactions`。该命令只补建两张互动表，可重复运行。旧星级评价直接显示在评论区，原讨论记录仍存于数据库。新安装由 `init-db` 建立完整表结构。

从 `/admin/` 的运营工作台进入「初中课程包」或「高中课程包」，再选择与学习端同名的「题型专项」或「真题模拟」。目录默认显示学习端可见的内容，可按状态切换到已下架资料并恢复公开。平台真题须填写公有领域或开放许可依据，用户公开资料需填写来源与公开传播依据。系统预置得言原创模拟短卷和专项。首次在既有实例启用题库，请执行 `python -m flask --app app:create_app init-banks` 建立题库表并增量导入原创资源。新安装使用 `init-db` 即可完成。附件保存在 `deyan` 的受权限控制的数据表中。

- **学习端**位于 `/learn/`。「得 · 学习」首页提供初中与高中的专项、真题四个入口，下方保留继续作答、学习统计、过去一年的学习日历以及学习记录。左侧「得 · 学习」的下级菜单是「我的题库」。以北京时间统计交卷和当前有效的草稿，每份草稿只记录最近一次保存。记录可原位筛选，首屏显示 6 条，再按每批 10 条追加。「得 · 课程」下的「初中英语」与「高中英语」分别提供本学段的题型专项和试卷，初中可按年级筛选。「得 · 复盘」下设「错题本」「生词本」「笔记本」，其中笔记本集中展示自己保存的课程总笔记和单题笔记。原有练习书签继续可用。
- **已发布课程**沿用 `/learn/courses`。家长可在题目旁打开陪练提示，老师可查看和打印备课讲义。既有实例部署新版学习端前，运行 `python -m flask --app app:create_app init-study` 增建账号学段偏好和答题草稿表。新安装通过 `init-db` 建表。
- **管理后台**位于 `/admin/`。选择初中或高中，再进入「题型专项」或「真题模拟」上传文档。可以查看预览、发布草稿、下架或恢复已发布资料。学生的作答关联交卷时使用的试题版本。

首次设置运营账号，在项目目录执行以下命令。

```powershell
.tools/python/python.exe -m flask --app app:create_app invite-operator
```

从本机 `instance/operator-invite.txt` 复制邀请码，到 `/admin/activate` 设置运营邮箱和密码。邀请码有效期为 24 小时，只能使用一次。在本机重新签发会替换前一次邀请。学生、家长或老师注册学习账号的入口为 `/register`。

在「高中课程包 → 真题模拟 → 导入整卷并拆分」上传标准高中英语 DOCX。导入识别听力、阅读、语言运用、写作四大部分及分节标题，要求原卷题号连续、阅读 A–D 各篇独立标记、填空以带题号的下划线标注。预览可核对材料与图表、按原题号补录答案、补传听力 MP3。确认发布后，整卷进入「真题模拟」，听力、阅读理解、七选五、完形填空、语法填空、应用文和读后续写进入「题型专项」。未补录答案的题不自动评分。DOCX 原件保存在整卷中，支持在对应材料里显示 PNG、JPEG 图表。扫描件或结构不同的文档可作为原始文件发布，不会拆题。

可以在发布前的试卷预览页上传第一节、第二节 MP3，也能在已发布整卷的「预览 → 上传或替换分节听力」中补传。系统同步更新整卷和听力专项，不创建新的题目版本。只提供整卷录音时，作答页会标明录音未拆分，并保留播放入口。

在初中或高中课程包的「题型专项 → 导入词汇」上传 DOCX 或 UTF-8 TXT。可用 Word 表格（含单词、释义列），也可每行写一个词条，如 `abandon — 放弃`。同一单词的不同释义会合并，每个词包最多 80 个词。发布后可在「得 · 词汇」进入词包，每 8 个词为一组，依次看词卡、跟打和默写。

高中词汇目录同时读取现有的 `deyan_vocab_edition`、`deyan_vocab_book`、`deyan_vocab_unit`、`deyan_vocab_lesson`、`deyan_vocab_entry`，不重建、不改写教材数据。教材可按版本筛选，后台导入高中词包时也可指定版本。带例句的小课可切换到整句跟打，进度与单词独立保存。上传文档可附 `英文例句`、`例句翻译` 两列（TXT 用 Tab 分隔）。只读词条不会强制进入拼写。既有实例部署时先执行 `python -m flask --app app:create_app init-vocabulary-training` 创建进度表，再重启服务。新安装使用 `init-db` 创建进度表。

网页作答保留原稿的段落格式与表格，并按屏幕宽度重排。需要原始分页和版式时，可从整卷或专项下载未修改的 DOCX。已有导入可用 `python -m flask --app app:create_app refresh-exam-layouts` 预检，再加 `--apply` 回填排版与大纲；仅当原稿、题序和图表匹配时更新，不修改答案或题目版本编号。

运营端发布上传资料时，会预检文件中可读取的使用限制和许可声明。发现限制时禁止发布，其他情况仍需登记可核查的授权依据。原题和听力音频分别核对。整卷的「预览整卷原稿」按 DOCX 原有顺序显示全部题目；可补充同一原卷导出的 PDF 以核对原始分页。此 PDF 仅在运营端可见。

学员可在作答页选择课程总笔记或某一道题的笔记。总笔记仅自己可见，既有笔记保留不变。单题笔记也默认私密，主动公开后，同一题的已登录学习者能查看昵称和笔记，可随时撤回。整卷和拆分专项中相同原题号使用同一份单题笔记。交卷和删除草稿不影响笔记。

从「整卷预览 → 维护标准答案」可补录或修订客观题答案和写作参考范文。标准答案同步到专项，已保存作答草稿保留，历史成绩按原版本查看。

结构化历年真题进入限时作答，默认 120 分钟，可通过 `DEYAN_TIMED_EXAM_MINUTES` 配置其他时长。作答可以任意跳题，答卷在截止时封存。在线时会自动交卷，离线或关闭页面时，重新打开或查看排行榜会结算截止前保存的答案。分页排行榜仅按同套同版最终总分（客观题与主观题之和）排序，同分并列。原卷标有各类题目分值时，按原分值计分，否则每道客观题 1 分。已提交但未评阅的主观题暂不计最终分，空白主观题按零分计。榜单只显示主动公开的最佳成绩与学习昵称、头像和时间，不公开答案。已有实例部署前运行 `python -m flask --app app:create_app init-study` 增建限时答卷及总分表。

在真题与模拟卷详情点击「开始作答」会直接进入全屏版式，浏览器支持时同时进入原生全屏。退出全屏可恢复常规导航，已经输入的答案和正在运行的真题倒计时不受影响。

写作评阅为可选能力。配置 `DEYAN_WRITING_AI_URL`、`DEYAN_WRITING_AI_KEY` 和 `DEYAN_WRITING_AI_MODEL` 后重启，提供方须兼容 [Chat Completions 接口](https://developers.openai.com/api/reference/resources/chat)。已有实例首次部署时先运行 `python -m flask --app app:create_app init-study` 增建单题笔记和评阅表。学生在答卷页同意后，服务才发送本题材料与作答。限时答卷的写作评阅分计入主观题得分，其他课程中的建议分单独展示。

## 功能与模板

- 首页：阅读依据、词汇回忆、写作修改的交互演示。
- 学习空间：今日学习、考试练习、词语练场、错题复习、笔记、生词本和写译工作台。
- 独立账号：邮箱密码注册登录，密码哈希、CSRF 校验和登录频率限制。
- 学习记录：草稿、作答、笔记、复习进度等按账号保存到 MySQL；断网时保留本地待同步副本，出现版本冲突时明确提示并支持导出，防止覆盖其他页面的数据。

学习端和管理后台的 Jinja 模板分别位于 `templates/library/`、`templates/studio/`，试卷与专项目录、上传、评论和答卷模板位于 `templates/bank/`，共用表单与布局位于 `templates/portals/`。首页、学习登录和原有专项练习外壳位于 `templates/deyan/`。

新增模块优先复用 `static/deyan/workspace.css` 的页宽、标题、卡片与间距规则。课程相关子页使用 `templates/library/_course_topbar.html` 的返回顶栏。页面壳可用 `node tests/browser/consistency.cjs` 在隔离测试服务上检查。

后端位于 `deyan/`。课程草稿、已发布版本、交卷记录分别保存在 `courses`、`course_editions`、`course_attempts`。课程库每次请求读取数据库当前发布的版本。`deyan/seeds/courses.json` 用于首次导入，单独执行 `python -m flask --app app:create_app seed-courses` 可补充缺失的种子课程。运营账号与邀请保存在 `operators`、`operator_invites`，学习账号与身份保存在 `learners`、`learning_profiles`。原有专项练习继续用 `learning_workspaces` 按账号、版本保存进度，接口为 `GET /api/workspace` 和 `PUT /api/workspace`。

参考内容中的原创示例题、教学音频和本地规则反馈得到保留。题库内的历年试卷由有权限的提供者上传。客观题按答题卡核对，主观题支持保存作答和参考讲评。

## 数据库隔离

应用仅读取 `DEYAN_*` 环境变量和 `instance/deyan.ini`，不读取旧业务配置。MySQL 数据库名不是 `deyan`、或配置额外数据库绑定时，应用拒绝启动。SQLite 仅供隔离测试和显式本地预览使用，正常配置不会自动降级到 SQLite。

旧司法局业务的接口、页面、模型、定时任务、迁移及部署脚本已移除。清理前源码备份在本机 `instance/backups/before-deyan-source.zip`；原有本地业务数据与密钥保留在忽略目录中，得言不读取或公开它们。不要把 `instance/`、`.env`、`.tools/` 或历史备份发布到静态文件目录。

## 验证与部署

```powershell
python -m pytest -q
python -m pip check
node --check static/deyan/learning.js
```

后端测试使用独立内存数据库，覆盖双端权限、题库公开与收回、附件访问、发布版本、作答保存和并发版本冲突。浏览器测试使用本地 Playwright 和 Chrome。先运行 `tests/browser/deyan_server.py` 启动端口 9010 的独立内存测试服务，再分别执行 `node tests/browser/deyan.cjs`、`node tests/browser/portals.cjs`、`node tests/browser/banks.cjs`、`node tests/browser/study-hub.cjs`。

Windows 用 Waitress；Linux 可用 `gunicorn -c wsgi.py 'app:create_app()'`。部署示例为 `deploy/deyan-web.service` 和 `deploy/nginx.conf`。生产设置 `DEYAN_ENV=production`、随机的 `DEYAN_SECRET_KEY` 并使用 HTTPS。健康检查为 `/health/live` 与 `/health/ready`。

使用所附 Nginx 反向代理时设置 `DEYAN_TRUST_PROXY_HOPS=1`，使登录频率限制使用真实客户端 IP；直接启动时保持 `0`。
