# 得词 Deci

Flask + SQLAlchemy 实现的词汇学习服务，提供网页学习区、小程序 API、教材挑战和运营发布命令。

## 本地启动

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe tools/setup_local.py
```

在 `instance/deci.ini` 填入 MySQL 和 OSS 参数，按需配置 Redis。初次初始化数据库时运行：

```powershell
.venv/Scripts/python.exe tools/init_database.py
.venv/Scripts/python.exe run_web.py
```

默认访问 http://127.0.0.1:9004/deci。Windows 也可运行 `deploy/start.ps1 -OpenBrowser`，用 `deploy/stop.ps1` 停止。

数据库已经建立时，执行 `python -m flask --app app:create_app init-deci` 创建缺失的业务表和账号表；`init-db` 为同一命令的别名。初始化不会导入正式教材或改写现有数据。

### 教学内容审核与发布

**正式上线必须通过教学验收。** 生产环境缺少有效的全库验收凭证时禁止启动。历史上只做来源校验的条目、未确认的文本和未听审的音频均会阻断验收。详见[上线前的教学验收](docs/textbook-import.md#5-上线前的教学验收)。

新增 PDF、勘误及复审请按[教材 PDF 导入与验收规范](docs/textbook-import.md)执行。使用 `tools/audit_textbook_integrity.py --require-signoff` 检查逐项复核缺口，使用 `tools/verify_course_assets.py` 从 OSS 回读教材素材。

教材导入和训练发布分开进行。先用 `python -m flask --app app:create_app course-mysql-init` 初始化或补齐课程表。批量导入时，词条和例句先进入独立 MySQL 库 `deci` 的待审队列。保留每册的原 PDF、`capture-checked.json` 及逐页取证文件。完成勘误、音频和教材原页的上传后，按册重新核对。工具默认使用 `instance/deci.ini`。

```sh
python tools/review_textbooks.py --edition <册次ID> --root <采集批次目录>
python tools/review_textbooks.py --edition <册次ID> --root <采集批次目录> --apply
python tools/decide_textbook_review.py --queue <册次ID>
python tools/decide_textbook_review.py --decisions <审核决定.json> --reviewer <审核人>
python tools/decide_textbook_review.py --decisions <审核决定.json> --reviewer <审核人> --apply
```

1. 对账时检查 PDF 和采集包校验值、词条清单、原文页码、词形、释义和录音。核对历史北京版试点教材时另传 `--pilot-pdfs <原PDF目录>`。省略 `--edition` 会检查所有已导入册次。相同证据保留审核结论，新增、变更或撤回的证据不能自动放行。
2. 队列逐行输出 JSON。按教材原页核对词性、各项释义和实际语境。词条的 `payload_json` 保留原文、采集释义和按顺序组织的 `senses`。单题可使用短释义，查词详情展示完整审核结果。原句按单元去重，不限句数。指令、残句、未经确认的 OCR、译文及有歧义的关联均不放行。原创拓展仅供全册巩固。
3. 审核决定保存为 UTF-8 JSON 数组。每项填写队列中的 `id`、`fingerprint`、结论 `state`（`approved`、`pending` 或 `rejected`）和依据 `reason`。先审词条，再审原句和关联。已有原句的关联还要填写 `target_id` 和从 1 开始的 `sense_no`。批准新候选句 `excerpt` 需填写中文译文 `zh` 和 `bindings`，用词条 ID 映射到本句对应的义项序号。工具生成并上传发音，写入原句、来源和已确认的关联。
4. 两个工具默认只预检。对账的 `--apply` 更新待审队列。只有审核工具的 `--apply` 才会提交审核决定。失效的指纹必须重新取证。发布后再用 `tools/audit_course_release.py` 检查关卡和玩法覆盖，缺少合格素材的玩法保持不可用。

#### 原创教学例句

原句不足时，查词页按每个义项最多补到两个不同语境。先展示教材原句和 PDF 页码，再展示标记为“得词原创”的例句。原创不写入教材原句表，不进入闯关，不贡献教材溯源率或教材覆盖率。质量检查的 `combined_*` 字段单列包含原创后的指标。

```sh
python tools/review_originals.py --stage <原创稿.json> --actor <作者> --apply
python tools/review_originals.py --queue
python tools/review_originals.py --decisions <复核.json> --actor <复核人> --apply
```

输入均为 UTF-8 JSON 数组。原创稿包含 `target_id`、从 1 开始的 `sense_no`、`en` 和 `zh`。复核人对照实际词条、词性、义项、中英文及适龄性填写队列中的 `fingerprint`、`state` 和 `reason`。审核人需独立于作者，命令行身份由操作者据实填写。结论可以是 `approved` 或 `rejected`，后者也可用于撤回。省略 `--apply` 只预检。批准后生成录音并核对素材，词条、原文、译文或录音引用改变后旧结论不再生效。

#### 例句初译与词组复核

扫描页的人工转录保存在 `tools/course_page_transcripts.tsv`，每行依次记录册次 ID、原 PDF 的 SHA-256、文件页码和英文原句。重跑对账时，逐页核对过的转录优先于只在空格或标点上有差异的 OCR 字符串。新增转录仍需单独审核。跨单元附注页可加第五列单元 ID，避免把同页另一单元的引文绑定到当前词条。

初译工具在独立环境安装 `ctranslate2` 和 `sentencepiece` 后运行。使用已解压的英译中模型目录，目录内应有 `sentencepiece.model` 和 `model/model.bin`。初译在本机执行。针对已有库，先运行上面的 `course-mysql-init` 补齐草稿表。

```sh
python tools/draft_textbook_translations.py --model-dir <英译中模型目录> --edition <册次ID> --apply
python tools/decide_textbook_review.py --queue <册次ID>
python tools/review_course_phrases.py --phrases tools/course_context_phrases.tsv --reviewer <审核人>
```

审核队列的 `draft_zh`、`page_check` 和 `flags` 仅供复核。单一文本块匹配只能证明该字符串出现在这一页。仍须查看上下文，确认断句、指代、数字、否定、词形和具体义项。审核决定必须显式填写最终 `zh` 和 `bindings`。草稿表按原句指纹关联，训练接口不读取草稿表。

词组清单每行填写原句 ID、已审核原句指纹、连续英文片段及其语境释义，用制表符分隔。词组工具默认预检，核实后加 `--apply` 发布。原句必须通过审核，片段只能在句中出现一次。原句撤回或变更会同时停用相关词组。全册巩固可使用标有原创拓展的素材，正式闯关只使用对应学习范围内审核通过的教材素材。

### 新版教材地图

正式教材统一导入应用配置的 MySQL。新版教材地图、内容和试练直接读取同一个 MySQL 库。配好目标库后，先创建课程表，再运行对应册次的 MySQL 导入命令。

```sh
python -m flask --app app:create_app course-mysql-init
python -m flask --app app:create_app course-mysql-import --bundle /path/to/first-lesson-bundle
```

北京版三年级上下册共用整册导入命令，按原 PDF 校验值识别册次。上册沿用首课的教材和关卡 ID。导入工具环境需安装 `pdfplumber`、`PyMuPDF`。应用和该导入命令默认使用 `instance/deci.ini` 的 `[OSS]` 配置，可通过 `DECI_COURSE_OSS_CONFIG` 单独指定文件。

```sh
book_pdf='/path/to/教材-义务教育教科书·英语 三年级下册.pdf'
python ../deci_app/tools/capture-course-book.py --pdf "$book_pdf" --output - \
  | python -m flask --app app:create_app course-mysql-import-beijing --capture - --pdf "$book_pdf"
```

教材目录、词汇和可提取的页文本保存在 MySQL。原 PDF、教材正面封面和 90 张原页预览保存在私有 OSS。小程序教材地图里的「查看教材内容」和运营后台「教材与题库」里的「新版教材内容」均可按册、单元、课次查看。

查词和自由选练使用 MySQL 中的新版教材。导入新册后，练习词汇来自教材词表。为听写、句子和短语玩法发布练习素材时，可把 `PDF 页码|sentence 或 phrase|英文原文|中文参考释义` 逐行传给 `python tools/release_course_practice.py <册次 ID> --oss-config <OSS 配置路径>`，并设置 `DECI_DATABASE_URL`。该工具在 macOS 或 Windows 上核对教材页正文、生成练习发音并上传私有 OSS，再将引用写入 MySQL。macOS 使用 Samantha，Windows 使用 Microsoft Zira Desktop；合成前展开 Mr/MR、Mrs 等称谓，并处理 PE、TV 等字母缩写。

三年级批量导入工具的额外依赖见 `tools/primary_textbook_requirements.txt`。`prepare_textbook_batch.py` 排除“北京版”目录并保留逐页采集结果；词表采集和 OCR 的册次范围见 `capture_primary_batch.py`。审校后的 `capture-checked.json` 才能传给 `import_primary_batch.py --root <批次目录> --mysql-config <配置路径> --apply`，该命令只写 MySQL，省略 `--apply` 会验证后回滚。同一审校包重复执行会复用现有册次，遇到不同包不会覆盖学习进度。

完成批次的审校 JSON 应保留用于续跑；重新采集后需重新核对差异。`publish_primary_audio.py` 补齐音频，`publish_primary_pages.py` 上传原页及封面，`audit_primary_batch.py` 核验词形发音、关卡、原页数量和既有北京版数据。这三个命令均显式接收 `--root`、`--mysql-config`、`--oss-config`；本地 JSON 是采集及审计记录，教材数据库始终为 MySQL。

初中九年级上册和高中必修第一册可将 PDF 的采集结果直接传给 MySQL 导入命令。以下示例从 `deci_manage` 仓库运行，把脚本和 PDF 路径换成对应册次即可。

```sh
python ../deci_app/tools/capture-pep-grade9a.py /path/to/grade9a.pdf - \
  | python -m flask --app app:create_app course-mysql-import-textbook --capture -
```

高中使用 `capture-pep-high1.py`。导入将册次、单元、关卡、词汇、题库和教材来源记录写入 MySQL，并在提交事务前验证每一关能开局。重复导入同一来源会返回现有结果。账号、进度和旧词库沿用现有表。首课样包只提供其中包含的课次，SQLite 工具用于离线编辑和测试。

## 代码导航

- `app.py`：应用工厂、功能注册、请求处理和健康检查。
- `config.py`、`ext.py`：配置和数据库扩展。
- `deci/identity.py`、`api.py`：账号模型、令牌、鉴权和接口契约校验。
- `deci/service.py`、`accounts.py`、`rounds.py`：学习接口、个人进度和回合结算。
- `deci/training_catalog.py`、`unit_practice.py`：训练目录、诊断题量与开局计划。学生能否开局以共用计划为准。
- `deci/training_round_state.py`、`challenge*.py`：活动回合状态、24 款游戏作答、评分、复测和发布。
- `deci/dictionary*.py`：正式词典与模块目录。
- `deci/textbooks.py`：已有教材表的只读适配。
- `deci/store.py`：业务存储、锁和错误定义。
- `deci/templates/`、`deci/static/`：网页模板和前端资源。
- `deci/docs/`：OpenAPI 契约与前端对接文档。
- `migrations/`：正式词库迁移；`tools/deci_audio/`：独立的 macOS 音频生成工具。
- `tests/`：接口、鉴权、数据一致性与挑战规则测试。

## 配置与已有实例

得词默认读取项目内的 `instance/deci.ini`，字段见 `config.example.ini`。启动进程已有的环境变量优先于 `.env`，两者均可覆盖 INI 对应项。更改后重启服务。

| 分段 | 用途 | 可覆盖的环境变量 |
|---|---|---|
| `[MYSQL]` | `host`、`port`、`user`、`password`、`database`。得词独立库使用 `database = deci` | `DECI_DATABASE_URL` 优先，其次为 `DECI_MYSQL_CONFIG` 指定的文件 |
| `[REDIS]` | `host`、`port`、`db`、`username`、`password`、`namespace`。用户名与密码分开填写，音频缓存使用二进制 | `DECI_REDIS_URL`、`DECI_CACHE_NAMESPACE` |
| `[OSS]` | `endpoint`、`bucket`、`access_key_id`、`access_key_secret`。资源工具还可使用 `oss_url` 和 `root_dir` | `DECI_COURSE_OSS_CONFIG` |
| `[MAIN]` | `env`、`url`、`debug`、`sql_echo`、`secret_key`。迁移配置时保留原会话签名密钥 | `DECI_ENV`、`DECI_SECRET_KEY` |
| `[SMTP]` | 预留，当前不发信 | 无 |

新环境运行 `python tools/setup_local.py` 时自动生成本地密钥。已有部署可以保留原库和存储桶，复制连接配置即可。请勿把带有真实密钥的 INI 提交到仓库。

已有账号继续使用独立库中的 `learners` 和 `operators` 表，ID 保持不变。教材目录、查词、复习与出题均以独立库导入的 PDF 教材为准。`deyan.` 仅作为兼容历史客户端的词条 ID 前缀，MySQL 不再使用 `deyan_vocab_*` 旧表。

本地数据、密钥和备份位于 `instance/`，请勿发布。新增忽略规则不会自动取消 Git 已跟踪文件的跟踪状态；已有仓库中的敏感文件应另行迁出版本控制。

### 独立库核验与首次迁移

日常核验可运行 `python tools/migrate_deci_database.py --check`。配置指向 `deci` 时只读独立库，检查表清单、账号引用和外键范围，统计总行数。应用、建库和教材导入工具会拒绝使用旧库 `deyan`。两份旧版 WordsFunny 词库 SQL 仅适用于该来源的首次导入。

以下步骤仅用于首次拆库。迁移工具只复制得词业务表、五张兼容词库表及关联的学员和运营账号，不自动删表、改配置或持续同步。旧库专用表清理后不再运行 `--copy`、`--resume` 或跨库比对 `--verify`。

1. 确认连接指向 `deyan`，新库 `deci` 为空且默认排序规则一致。执行 `python tools/migrate_deci_database.py --check` 只读盘点。
2. 暂停所有得词写入，包括服务、定时任务和导入脚本。执行 `python tools/migrate_deci_database.py --copy`。中断后仅在未切库且确认目标为本次副本时使用 `--resume`。续传先检查已有行，只补缺失数据，发现冲突即停止。
3. 停写期间运行 `python tools/migrate_deci_database.py --verify`，核对结构、外键、账号范围、行数和每列数据。任何不一致都应在切换前处理。
4. 将 `instance/deci.ini` 的 `[MYSQL]` 设为 `database = deci`，检查环境变量覆盖项，保留签名密钥和小程序加密密钥。重启得词服务及相关任务，确认 `/health/ready` 返回 `database=deci`。新库开始写入后，回切前须先处理两库数据差异。

## 小程序和运营

```powershell
python -m flask --app app:create_app deci-configure-wechat <AppID>
python -m flask --app app:create_app deci-create-operator editor@example.com
python -m flask --app app:create_app deci-staff-token editor@example.com --role publisher
```

前两条命令分别隐藏提示输入 AppSecret、运营密码。配置加密密钥保存于 `instance/deci-config.key`，多实例通过 `DECI_CONFIG_KEY` 共享。

小程序通过 `POST /deci/v1/sessions` 换取有效期两小时的 Bearer 令牌。运营令牌支持 `editor`、`publisher`。网页 Cookie 鉴权的写入仍要求 CSRF；API 写入要求 `Idempotency-Key`。详细契约见 `/deci/v1/openapi.json`。

教材游戏改用 PRD 的 24 个玩法编号和新版题面，正式启用前须通过 `deci-publish-unit` 发布审校包。参见 [24 款游戏开发对接](deci/docs/24款游戏开发对接.md)。

教材闯关地图支持主题章节、解锁缺口、定向复测和历史三星。接口和运营配置见 [闯关地图开发对接](deci/docs/闯关地图开发对接.md)。

每日挑战赛网页位于 `/deci/daily`，小程序可接入 `/deci/v1/daily`。上线需要发布各日各年级的 10 题审校包，并启用定榜作业。参见 [每日挑战赛开发对接](deci/docs/每日挑战赛开发对接.md)。

### 教材游戏内部验收

微信开发者工具在未指定 `apiBase` 时连接本机 9005。使用联调 MySQL 和课程 OSS 配置，保持登录密钥一致。内验机本月新报名免费，原有报名条款沿用收据。重启内验服务时可以在同一 PowerShell 进程中执行以下命令。

```powershell
$env:DECI_ENV = 'development'
$env:DECI_DAILY_FREE_FROM = '2026-12'
python run_web.py --host 127.0.0.1 --port 9005
```

Web 默认不启动赛事任务。用 `python -m flask --app app:create_app deci-daily-prepare --dry-run` 只读预检北京时间当天的一期题包。去掉 `--dry-run` 才会写入，已有版本和已取消场次保留。备题与定榜各有独立的定时器模板，见[每日挑战赛开发对接](deci/docs/每日挑战赛开发对接.md)。

在项目根目录运行下列只读核验，依次检查勘误、闯关题源与判分、教材原句与词义覆盖。默认只输出到终端。

```powershell
python tools/course_quality.py --mysql-config instance/deci.ini --oss-config instance/deci.ini
python tools/audit_course_release.py --mysql-config instance/deci.ini
python tools/course_quality_goals.py --pilot-pdfs "<北京版试点原始 PDF 目录>" --gaps 20
```

#### 教学质量验收

| 指标 | 验收口径 | 目标 |
| --- | --- | --- |
| 正式训练中的未确认内容 | 逐关核对生成题目的所有引用、审批指纹、英文和释义，发现缺失、失效或原创拓展立即报错 | 0 条 |
| 已发布教材原句可追溯率 | 核对 PDF 文件哈希、文件页码、单元及页内原文或逐页核实的转录，排除原创拓展 | 100% |
| 核心词汇例句覆盖率 | 各册核心词条中，至少有一条通过审核且绑定到具体义项的原句 | ≥90% |
| 高频多义词义项覆盖率 | 每条高频多义词的每个教材义项都至少有一条核准原句，按完全覆盖的词条计 | 100% |
| 重点词语境 | 每个重点词条至少有两条去重的原句。优先配 2～3 条，允许继续增加 | 100% |

按各册词条 ID 统计，跨册同形词之间不借用例句。没有教研清单时，用相同英文词形在至少 5 册教材出现作为高频及重点词的暂定口径。可用 `--priorities <文件路径>` 指定 UTF-8 TSV，每行是 `frequent` 或 `focus`、一个制表符及词条 ID。两组均须提供。来源或审批异常会使检查失败，覆盖目标未达到时可用 `--strict` 让验收返回失败。`--gaps` 列出缺例句和缺义项的具体词条。审核优先核对原文、实际语义及语境差异，重复句子和待审初译不计入覆盖。

原始采集保留不变，勘误按教材和词条 ID 比对原值。`tools/course_errata.tsv` 中的后三列是修订后的英文、释义和音标。新导入的小学教材经过同一校验。原创拓展源文件为 `tools/course_extension.tsv`，只在全册巩固缺少对应题型时使用。运行 `tools/publish_course_extension.py` 时，默认只预检，指定 `--apply` 才写入 MySQL 和 OSS。

### 教材游戏与原声

大厅按认词、听音、拼词、跟读、搭配、组句展示 29 款游戏。保留写作等原有能力记录。首页和地图打开同一游戏列表。客户端用 `mode=learn` 开局，兼容旧链接。每关每款游戏每天 4 次，超级会员 6 次，计时后扣次，续局不重扣。错题巩固不扣次数。

任一标为 `advances=true` 的游戏达标即可过关。服务端根据当前关卡、素材来源和评分能力决定能否结算首通。首通发放金币和经验，下一局沿用当前玩法并读取最新关卡。跟读与写作自评、全册巩固、通关后重玩保留学习记录，不发首通奖励。体验券和整单元复习保留各自的使用规则。

教材地图将跨日答对记为熟悉，只有通过间隔 1、3、7 天的三次到期复测才计入掌握。推荐取本册近 14 天各能力最近 6 轮客观首答，至少答过 3 题、错过 2 题且正确率低于 80% 才提示。

### 版本与会员特权

学生首页左上角「学生版」或「我的 → 切换版本」打开选择页。家长版、教师版首页顶部也有「切换版本」。本机按登录账号记住常用版本。版本控制首页和常用工具，服务端按真实账号、已确认的家庭关系及学员会员有效期判断访问权限。通过老师的链接进入练习不会更改常用版本。

| 版本 | 使用场景 | 数据边界 |
|---|---|---|
| 学生版 | 选教材、练习闯关、复习、挑战、查看进步与确认绑定 | 只修改自己的答题和学习记录 |
| 家长版 | 绑定多个孩子、设置七天目标、查看进步、陪练与订单 | 仅查看已授权孩子的报告，不能替孩子闯关或领学习奖励 |
| 教师版 | 按六种能力选择课堂任务、复制任务、分享练习和看参与情况 | 自选身份，仅有自愿参与的汇总人数，不能查看学生成绩或家庭信息 |

学生版「我的 → 会员特权」及「超级会员 → 查看全部会员特权」列出使用条件、普通额度和会员额度。家长版选择孩子后可进入该学员的特权中心。额度、可用装扮和个人学习数据由 `GET /me/privileges` 实时返回。亲子陪练和薄弱词卡自评不计入闯关、记忆等级或学习天数。

### 家长服务与会员

在小程序「我的 → 超级会员」核对学员编号，在管理后台「学员 → 学员详情」选择授权来源及期限，生成邀请码。12 位邀请码仅显示一次，绑定指定学员，7 天内可领取一次，重新生成会替换旧码。已开通的账号从原到期时间顺延。通过「我的 → 超级会员 → 输入邀请码」领取。授权与支付分开，核销成功只代表权益已生效。小程序扩展配置 `wechatService: true` 可在配置好微信客服后启用原生会话，默认提供站内咨询。

「我的 → 家长周报」展示当前学员的免费打卡概览及陪练建议。会员还能查看最近七天的学习记录和复习建议。此入口沿用当前学员登录态。

「我的 → 我的进步」生成家庭码。家长用另一个账号在「切换版本 → 家长版」填写家庭码，孩子端刷新并核对账号后同意。家庭码和待确认申请各有效 10 分钟。双方都可解绑。每名孩子可关联两名家长，每名家长可关联六名孩子。最近七天的天数目标由家长和孩子共用。学习天数仅计有有效作答的完成记录，跟读自评不计准确率。认词和拼词的到期复测单独记录实际跨过的日历天数，从功能启用时开始积累。

「切换版本 → 教师版」可选择练习方向、复制课堂任务或主动分享。接收人可以直接练习，也可以自愿参加统计，退出后移除推荐关联。老师仅能看到接受人数，至少五人接受后可查看其中七天内完成过练习的人数。教师身份由使用者自选。后台「家庭与转化」按北京时间查看首练后的次日、第七日留存、家庭自报月预算和推荐参与。未回答、只考虑免费、愿意考虑付费分开统计。

会员交易仅供内部验收，没有真实支付渠道。默认关闭，可在独立测试环境将 `DECI_FAMILY_TEST_IDS` 设为逗号分隔的专用测试账号编号。家长和孩子均须在列表内并已绑定。家长端模拟下单，15 分钟内可模拟付款或取消。模拟付款会修改测试学员的实际会员到期时间。后台「家庭与转化」复核模拟退款，批准后回收剩余期限。订单金额为演示值，不计营收。不要将真实用户加入列表。

原声生成工具单独使用 `tools/requirements-game-score.txt`。运行 `python tools/game_score.py` 会在 `instance/game-score` 渲染 29 首循环配乐和 116 个短音效。运行 `python tools/publish_game_score.py` 仅校验本地文件，加 `--verify` 可核对 OSS 线上文件。显式使用 `--upload` 才上传，新文件按内容哈希命名，全部通过公开 HTTPS 回读后才更新相邻小程序项目的 `app/gameplay/shared/score-assets.js`。小程序只携带清单，教材音频和录音优先播放。

### 其他学习功能

动物驿站提供栗栗领养、跨日故事、常驻本领任务与树屋工程。参见 [动物驿站开发对接](deci/docs/动物驿站开发对接.md)。

小程序的「我的」提供显式微信登录、个人设置、好友对战和反馈入口。参见 [我的与登录开发对接](deci/docs/我的与登录开发对接.md)。

「词库」与「我的」提供按个人已有学习记录排期的遗忘曲线复习，独立于地图复测和金币。参见 [遗忘曲线复习开发对接](deci/docs/遗忘曲线复习开发对接.md)。

每日抽奖复用学习者金币钱包，奖品和概率通过接口公示。参见 [每日抽奖开发对接](deci/docs/每日抽奖开发对接.md)。

完成有效练习自动打卡，金币可兑换收藏，家长周报汇总最近七天。接口与新赛季免费规则见 [学习闭环与家长周报开发对接](deci/docs/学习闭环与家长周报开发对接.md)。

Jinja2 管理后台位于 `/deci/admin`，使用现有运营账号。参见 [管理后台开发对接](deci/docs/管理后台开发对接.md)。

## 验证与部署

```powershell
python -m pytest -q
python tools/check_quality.py
python -m pip check
```

连接联调 MySQL 后，可运行 `python -m flask --app app:create_app deci-audit-product .tools/deci-product-audit.json`。
报告按学生实际开局口径区分满 8 词、短练、无题及损坏题面，并列出每册地图首个不可达单元、未来赛题缺口、教材音标音频和外部依赖状态。核验使用 MySQL 只读事务，不创建学员或修改发布数据。

小程序 `docs/openapi.json` 是 [服务端契约](deci/docs/openapi.json) 的副本。更新接口后可运行
`python tools/check-deci-contract.py ../deci_app/docs/openapi.json`，防止服务端与小程序文档漂移。

Windows 使用 Waitress；Linux 使用 `gunicorn -c wsgi.py 'app:create_app()'`。示例配置见 `deploy/deci-web.service` 和 `deploy/nginx.conf`。生产设置 `DECI_ENV=production`、随机的 `DECI_SECRET_KEY` 并启用 HTTPS；使用附带的单层 Nginx 代理时设置 `DECI_TRUST_PROXY_HOPS=1`。

`/health/live` 检查进程存活，`/health/ready` 检查得词账号、进度和小程序配置表是否可查询。正式教材为可选数据源，未接入时相关接口返回 `TEXTBOOK_SOURCE_UNAVAILABLE`。

### 公共教材与词书 Redis 缓存

未配置 `[REDIS] host` 和 `DECI_REDIS_URL` 时直接查询数据库。将 `DECI_REDIS_URL` 设为空字符串也可关闭缓存。启用 Redis 后，
教材与单元目录、词书目录/元数据、词条释义优先读 Redis，未命中才读数据库并回填。
默认目录有效期 600 秒，词条有效期 3600 秒，可通过 DECI_CACHE_CATALOG_TTL
和 DECI_CACHE_WORD_TTL（秒，0 表示关闭对应缓存）调整。批量导入或词表更新后，
可更新 DECI_CACHE_NAMESPACE 并重启所有实例立即切到新缓存，旧键会按有效期淘汰。
Redis 暂不可用时自动回源。账号、库存、余额、学习进度、题库版本及对局状态仍读数据库。
教材地图和游戏列表共用的教材、课次和玩法信息默认缓存 120 秒，可通过 `DECI_CACHE_COURSE_TTL` 调整。录音等 1 MiB 以内的教材素材按 SHA-256 校验，默认缓存 3600 秒，可通过 `DECI_CACHE_MEDIA_TTL` 调整。两项设为 0 即可分别停用。

公开图片和游戏原声默认从 OSS 读取。配置好指向同一存储桶的 HTTPS 加速域名及小程序合法域名后，设置 `DECI_CDN_ORIGIN` 并运行 `python tools/configure_game_cdn.py --origin $env:DECI_CDN_ORIGIN`。命令逐一验证加速域名返回的内容哈希，成功后才写入小程序资源地址。服务端使用相同环境变量，验证成功后再重启。回退时运行 `python tools/configure_game_cdn.py --reset`，清空服务端变量并重新发布。私有教材录音继续经受控接口读取。
