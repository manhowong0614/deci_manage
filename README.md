# 得词 Deci

Flask + SQLAlchemy 实现的词汇学习服务，提供网页学习区、小程序 API、教材挑战和运营发布命令。

## 本地启动

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe tools/setup_local.py
```

编辑 `instance/deci.ini` 的 MySQL 连接参数，然后运行：

```powershell
.venv/Scripts/python.exe tools/init_database.py
.venv/Scripts/python.exe run_web.py
```

默认访问 http://127.0.0.1:9004/deci。Windows 也可运行 `deploy/start.ps1 -OpenBrowser`，用 `deploy/stop.ps1` 停止。

数据库已经建立时，执行 `python -m flask --app app:create_app init-deci` 创建缺失的业务表和账号表；`init-db` 为同一命令的别名。初始化不会导入正式教材或改写现有数据。

### 新版教材地图

正式教材统一导入应用配置的 MySQL。新版教材地图、内容和试练直接读取同一个 MySQL 库。配好目标库后，先创建课程表，再运行对应册次的 MySQL 导入命令。

```sh
python -m flask --app app:create_app course-mysql-init
python -m flask --app app:create_app course-mysql-import --bundle /path/to/first-lesson-bundle
```

北京版三年级上下册共用整册导入命令，按原 PDF 校验值识别册次。上册沿用首课的教材和关卡 ID。导入工具环境需安装 `pdfplumber`、`PyMuPDF`，应用和导入工具均使用 `DECI_COURSE_OSS_CONFIG` 指向 OSS 配置。配置文件沿用 `[OSS]` 的 `endpoint`、`bucket`、`access_key_id` 和 `access_key_secret`。

```sh
book_pdf='/path/to/教材-义务教育教科书·英语 三年级下册.pdf'
python ../deci_app/tools/capture-course-book.py --pdf "$book_pdf" --output - \
  | python -m flask --app app:create_app course-mysql-import-beijing --capture - --pdf "$book_pdf"
```

教材目录、词汇和可提取的页文本保存在 MySQL。原 PDF、教材正面封面和 90 张原页预览保存在私有 OSS。小程序教材地图里的「查看教材内容」和运营后台「教材与题库」里的「新版教材内容」均可按册、单元、课次查看。

查词和自由选练使用 MySQL 中的新版教材。导入新册后，练习词汇来自教材词表。为听写、句子和短语玩法发布练习素材时，可把 `PDF 页码|sentence 或 phrase|英文原文|中文参考释义` 逐行传给 `python tools/release_course_practice.py <册次 ID> --oss-config <OSS 配置路径>`，并设置 `DECI_DATABASE_URL`。该工具在 macOS 上核对教材页正文、生成练习发音并上传私有 OSS，再将引用写入 MySQL。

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

配置使用 `DECI_*` 环境变量和 `instance/deci.ini`，不再加载得言配置。迁移已有部署时，将原连接参数复制到新配置，原会话密钥配置为 `DECI_SECRET_KEY`。数据库名可继续填写实际使用的现有库名，无需移动数据。

常用变量：`DECI_DATABASE_URL`（覆盖 INI）、`DECI_MYSQL_CONFIG`（显式指定 INI）、`DECI_SECRET_KEY`、`DECI_ENV`、`DECI_TRUST_PROXY_HOPS`、`DECI_AUDIO_BASE_URL`、`DECI_CONFIG_KEY`。

已有账号继续使用 `learners` 和 `operators` 表，ID 保持不变。旧教材的 `deyan_vocab_*` 表名及 `deyan.` 词条 ID 前缀作为数据兼容契约保留；查询集中在教材适配模块中。新词库使用 `deci_vocab_*` 表。清理源码不会删除或重命名数据库表。

本地数据、密钥和备份位于 `instance/`，请勿发布。新增忽略规则不会自动取消 Git 已跟踪文件的跟踪状态；已有仓库中的敏感文件应另行迁出版本控制。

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

DECI_REDIS_URL 未配置时直接查询数据库。设置为应用专用 Redis 地址后，
教材与单元目录、词书目录/元数据、词条释义优先读 Redis，未命中才读数据库并回填。
默认目录有效期 600 秒，词条有效期 3600 秒，可通过 DECI_CACHE_CATALOG_TTL
和 DECI_CACHE_WORD_TTL（秒，0 表示关闭对应缓存）调整。批量导入或词表更新后，
可更新 DECI_CACHE_NAMESPACE 并重启所有实例立即切到新缓存，旧键会按有效期淘汰。
Redis 暂不可用时自动回源。账号、库存、余额、学习进度、题库版本及对局状态仍读数据库。
