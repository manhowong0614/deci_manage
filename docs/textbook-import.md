# 得词教材 PDF 导入与验收规范

适用于新增教材、重采集、勘误、补充原句、替换音频。正式数据使用 `instance/deci.ini` 指向的独立 MySQL 库 `deci`。密钥、原书、采集包、审核决定和临时清单保存在受控目录，不提交到 Git。

**一条记录只要仍有争议，就留在待审区。** 整册验收要覆盖词条清单、原页定位、逐项复核、音频和真实出题。校验和能证明文件一致，无法证明翻译正确。任何未通过的项目都要注明范围，不能用平均准确率抵消。

## 1. 先清点，再按版式取证

1. 每批使用新目录。按出版社、学段、年级、册次、版次、ISBN（如有）、PDF 页数和 SHA-256 建清单。逐册核对封面、版权页、目录与正文单元。相同文件改名后仍算重复。不同 PDF 不可覆盖同一已审册次。小学三年级本批规则继续排除北京版，历史试点仅参加核验。
2. 保留原 PDF、原始文字层、扫描页图、OCR 行框与置信信息（如有）、单元页段、印刷页码和从 1 开始的 PDF 文件页码。坐标需标明取自 PDF 还是 OCR 图片。双栏按列读，跨行和跨页需要同时检查上一行和下一行。
3. 新版式先核对一整单元、词表首尾、换栏、跨页、多义词、专名和扫描页，确认解析器适用后再跑整批。按册对照单元词表与字母索引，逐条记录补收、重复、排除及其原因。原书缺页、空单元、重复词条或两份清单数量不一致且没有核实依据时中止。
4. 原 PDF 和 `capture-checked.json` 以校验值固定版本。已导入册次用勘误保留原始证据。禁止直接覆写旧采集包或根据文件名复用结论。每本书保留稳定的词条 ID 和单元归属。

## 2. 教学内容逐项核对

| 检查项 | 必须做到 | 必须拦下的情况 |
| --- | --- | --- |
| 英文词头 | 对照整行，保留大小写、专名、冠词、介词、连字符、可选成分和搭配 | 音标分隔后把 `in spite of` 读成 `in spite`、把 `mashed potatoes` 截成 `mashed` |
| 中文与词性 | 按原书顺序保留每个词性和义项，逐一核对用法说明、书名号、括号与异体字 | `taste` 漏系动词，`swing` 的“秋千”变成“秋干”，词性标签混入释义，罕见字拆到相邻词条 |
| 原页 | 扫描件、缺字、断栏和不一致处放大原图，核对相邻行。人教版高中双栏另按原页文字坐标核对 | 两层文本都错仍相互吻合。例见必修第二册 PDF 第 110 页，`dolphin` 为“海豚”，`Yangtze River Dolphin` 为“白𬶨豚” |
| 音标与录音 | 单词和词组分别核对。分清英美音、称谓、缩写、数字、专名、多音词及斜线两侧的完整形式 | 局部 IPA 冒充全词组音标，称谓 Mr. 拆成字母，混合现实 MR 误读为称谓。缺失合成文本、测试录音、串音、截断、静音 |
| 教材原句 | 从正文、对话、阅读、注释提取完整句。核对同栏下一行，特别是所有格的撇号被识别成问号时。保留原页、单元、原标点、句首称谓。单元内去重，不设固定句数 | 课堂指令、填空、残句、拼接、改写、漏掉主语或称谓、原页无法定位 |
| 译文及关联 | 逐句核对主宾关系、否定、时态、数量、专名和语气。确认同册同单元、真实词形及从 1 起算的具体义项 | 只按词形命中、将 `Henry` 当作 `Henry Adams`、同形异义、跨册借句、用自动译文直接发布 |
| 补充内容 | 教材语境不足时才补充原创。作者与复核人必须不同，按具体义项审核，展示“得词原创” | 原创冒充教材原句、进入正式闯关、计入教材溯源率。全册拓展与教材题材也要分开 |

教学复核人逐条确认英文、译文、词性、义项、页码与发音。录音需对照实际播放核听，特别是多音词、句子重音和专有名词。审核意见应写明核对的页码、上下文、音频与判断依据。证据不足时使用 `pending`，明确不合格使用 `rejected`。系统不能替代这一步。

## 3. 执行顺序

以下命令在仓库根目录使用项目 Python 环境运行。将尖括号参数换成实际值。原书、批次和队列路径有空格时加引号。

### 三个学段同时增量入库

从同时包含“小学”“初中”“高中”三个目录的根路径运行。新批次使用独立目录，同批断点续跑保留原目录。按整份 PDF 的 SHA-256 检查得词库，改名、移动和同批副本都不重复写入。沿用小学三年级北京版的排除范围，已有记录保持不动。复核封面、所属学段、年级、出版社和册次，名称含混的文件需对照封面和整份文件的校验值。高中不从必修编号反推年级。

```powershell
$books = 'E:\副业\英语课本教材（小初高中）'
$batch = 'instance/textbook-inbox-<批次>'
python tools/intake_textbooks.py $books --root $batch --action prepare
python tools/intake_textbooks.py $books --root $batch --action preview
python tools/intake_textbooks.py $books --root $batch --action apply
python tools/ocr_textbook_batch.py $batch --intake-workers 4
python tools/intake_textbooks.py $books --root $batch --action archive
python tools/intake_textbooks.py $books --root $batch --action audit
python tools/intake_textbooks.py $books --root $batch --action queue
```

每条命令成功后再进行下一步。清点显示新增 0 册时，无需重新执行导入。若前次在写库后中断，在原批次继续 OCR、归档和核验。任一步发现文件、页码、哈希、访问权限或识别证据冲突时停止该批，查明原因再继续，不能清空旧记录重试。

- `preview` 按册回滚，`apply` 按册提交并回读。收录状态为 `pdf_review_pending`，只登记教材、来源、原始文字层和页面证据。没有单元、关卡或训练内容，不展示在学生书架。已有相同 PDF 时，不能再用另一个教材 ID 写入。
- 原文件在得词 OSS 以私有对象保存。首次归档下载核对 SHA-256，此后校验私有权限、ETag、长度和归档凭据。OCR 与原生文字分开保存，复扫只可补页，不能覆盖旧证据。重复水印、词性符号和页眉都可能使扫描件看似有英文正文。
- `review-index.json` 按册列出所有物理页。先看 `risks`，再看 `cues` 中的词表标题、语法标签和双语线索。`review_lines` 是本页 OCR 数组里从 1 开始的低置信度行号。0.90 仅用于安排人工复核顺序。高置信度、双引擎结果相同和哈希通过均不能替代逐条审核。
- 从索引定位原件，另行核对单元、词表、变形、词性、义项、正文、配音与例句关联。核准的教学包必须复用同一来源并保留历史证据。禁止直接修改待审标记、复制到新教材 ID 或使用旧版专用采集器的固定年级和页码。原书与正文有冲突时记录两个页码，暂停对应词条及其派生练习，取得勘误依据后重审。

### 待审词表和逐义录音

在全册登记、页证据核验和首次 OCR 完成后执行。先应用 `migrations/20261216_deci_review_drafts.sql`。词表和录音草稿只写入独立的待审表。以下命令中的目录沿用本批次的 PDF 根目录和采集目录。

```sh
python tools/draft_glossaries.py "<PDF 根目录>" --root "<采集目录>" --rescan
python tools/draft_glossaries.py "<PDF 根目录>" --root "<采集目录>"
python tools/draft_glossaries.py "<PDF 根目录>" --root "<采集目录>" --apply
python tools/draft_glossaries.py "<PDF 根目录>" --root "<采集目录>" --verify
```

- 每次先比对原件 SHA-256、PDF 物理页、原始文字、坐标及数据库中的页证据。遇到乱码、不可复制的中文或重复文字层时，从页面重新渲染识别。遇到 `vegetablevegetable` 等异常，禁止直接按长度砍半。
- `glossary-review.tsv` 按出现位置列出候选。文字层定位依次为行号、起始字符、结束字符。行号从 1 开始，字符从 0 开始，结束位置不包含在内。OCR 定位为从 1 开始的原始框编号，补识别的框见草稿中的 `raster`。同页重识别版本通过 `supersedes` 标明旧指纹。只核对当前版本，不叠加统计。草稿内的音标片段不可直接用于合成。
- 人教版（苗兴伟）及人教大同版四至六年级的双栏词表按 PDF 原页坐标分栏。来源为 `pdf_boxes` 时，`column` 是从 1 开始的栏号，`reference` 是书中标注的课文页码，`boxes` 是原页文字框。逐页对照页码标记总数，核查续行、跨栏和编号义项。仅在另一页出现完全相同的词头、完整释义和印刷页码时才生成跨栏候选，保留 `parallel_page` 以便回看。单元表和字母索引须分别计数。
- 对照原图修订 OCR 候选时，在 `tools/course_glossary_errata.tsv` 记录整册 SHA-256、PDF 文件页、识别框编号、原始片段、修订词头和释义。原始识别框和 `raw` 保持不变，遇到定位或原文变化时中止。标记 `verify_transcript` 的修订稿还需复核，不能用于训练。
- 检查单元词表和字母索引，逐列对照上下行及跨页续行。逐义核对一词多性、例示、括注、星号及课文页码。英文解释的末行不得用作词头。无候选的页面仍需按原页排查遗漏。多个独立词表中的重复项应保留各自出处。
- OCR 高分和二次识别一致都可能漏字。例如 `baa` 曾从“咩咩叫”漏成“叫”，`gossip` 曾漏掉“蜚”。对扫描页必须回看印刷行。历史文本核验仅可记录核对范围，单独的 OCR 或文本层匹配均不足以完成终审。
- 原句先排查跨栏串接、习题指令、标题和句界，再核对译文、否定、专名和上下文。自动翻译只补充当前指纹缺失的草稿。重新采集导致证据变更时，旧记录不得继续用作确认依据。

逐义听审使用 Windows 的 Microsoft Zira Desktop。先在 `tools/course_sense_readings.tsv` 配好待核读法，再执行以下命令。

```sh
python tools/prepare_sense_audio.py --apply
python tools/prepare_sense_audio.py --verify --output "<采集目录>/sense-listening.html"
```

按教材、页码、义项与词性分别听完整段音频。名动词共用一个义项时分开核对。候选音频使用私有 OSS，读取后逐字节校验。离线页面含音频和教材片段，仅限内部使用。导出的 JSON 仅记录听审意见，不能代替上线验收的签名清单，也不会更换在用录音。

### 逐义核音与争议复核

- 先核对原 PDF 的词头、词性、中文释义、缩写、正文位置和例句。把 `the World Wide Web` 后面的 `abbr. WWW` 作为缩写关系单列。只有“这、那”等释义的 `the` 需要补足特指语境，单独配对会和指示词混淆。
- 逐义检查先确定训练口音。原书音标和原文照存，美音草稿采用 [Cambridge 美音读音](https://dictionary.cambridge.org/pronunciation/english/) 中对应的义项。按 [bow](https://dictionary.cambridge.org/pronunciation/english/bow)、[patent](https://dictionary.cambridge.org/us/pronunciation/english/patent)、[buffet](https://dictionary.cambridge.org/pronunciation/english/buffet) 具体所指选择读音。遇到未收录的义项或混合义项时，先拆分核实，再生成草稿。
- 参考 [upload](https://dictionary.cambridge.org/pronunciation/english/upload) 和 [protest](https://dictionary.cambridge.org/us/pronunciation/english/protest) 的美音重音分别合成。按所选美音方案，[download](https://dictionary.cambridge.org/pronunciation/english/download) 和 [export](https://dictionary.cambridge.org/pronunciation/english/export) 的名动词可以共用录音，[upset](https://dictionary.cambridge.org/pronunciation/english/upset) 的动词和形容词也可共用。每条义项关联都要单独听审。
- 教材页和义项已经核实、仍需听原有录音的记录，在 `course_source_holds.tsv` 原证据指纹对应的说明开头写入“原页文本已复核，待听审。”。执行上面的 `--verify --output`，按“原页已核 · 原有录音”筛选。工具读取该证据绑定的 OSS 文件，核对词头、来源、校验值、采样格式和录音完整性。记录仍处于隔离状态。
- 教材原译与教学解释分开保存。数量与频率、一般疑问与特殊疑问、从句限定范围需要逐项核实。修订译文放在 `deci_course_translation_draft`，关联具体记录和指纹。草稿不能直接覆盖原译或触发发布。

### 区分真实语境与练习题

1. 提取原句时保留物理页、原文、阅读顺序和题目说明。核验正文前后段、对话说话人、题干和选项。判断题可能故意陈述错误事实，改错题、选择题选项、被挖空的句子和跨栏拼接内容不能当作正确例句。
2. 同一页出现风险题型时，编译器用 `exercise_context_required` 暂停相关候选。对照原件确认某句确实独立完整后，才可在 `tools/course_reviewed_passages.tsv` 记录 PDF 的 SHA-256、物理页号、逐字原句和版面定位说明，四列用制表符分隔。换页、换文件或改动原句都需要重查。记录仅说明所在语境，译文、具体义项、音频仍须分别审核。
3. 已发现的错例在 `tools/course_source_holds.tsv` 按记录隔离。先修订来源并重新编译，再复核关联词组、例句和义项。关联任一端撤下时暂停已通过的关联。不得用批量批准、清理历史或更改审核理由代替复核。
4. 核译时回看说话人、插图和上下文，区分文具和人物、天气和主观评价等义项。自动检查只提供线索。待审译文和单纯通过文本复核的记录均不能作为听审签名。

### 已有指定版式的独立采集

```sh
python tools/prepare_textbook_batch.py "<PDF目录>" --output "instance/textbook-batch-<批次>"
python tools/ocr_textbook_batch.py "instance/textbook-batch-<批次>"
```

按需执行 OCR。上述命令只清点和提取证据。接下来用适配该版式的采集器生成每册的 `capture-draft.json`，核对完整词表后生成 `capture-checked.json`。既有采集器中有特定书目的页码和版式映射，遇到新版本需先验证。每个采集子目录的 `source.json` 必须与清单、PDF 和采集包匹配。

### 按学段预检和写入待审区

```sh
python tools/import_primary_batch.py --root "<批次目录>" --mysql-config instance/deci.ini
python tools/import_secondary_books.py --root "<批次目录>" --mysql-config instance/deci.ini
```

选择对应的一条。默认逐册回滚。核对命令退出码和每册结果后，原命令加 `--apply` 才提交。批次按册事务处理，部分失败要按册核对已提交内容。已有相同包不覆盖，新内容进入待审。中学工具的 `--prepare` 会写采集包，只用于新批次。小学导入器当前面向三年级，其余年级要先确认映射。

```sh
python tools/publish_primary_pages.py --root "<批次目录>" --mysql-config instance/deci.ini --oss-config instance/deci.ini
python tools/publish_primary_audio.py --root "<批次目录>" --mysql-config instance/deci.ini --oss-config instance/deci.ini
python tools/publish_secondary_audio.py --root "<批次目录>" --mysql-config instance/deci.ini --oss-config instance/deci.ini
```

页面工具上传封面与原页，音频按学段选一个。上传工具会实际写入 OSS 和素材绑定。合成前检查读法表，合成后回读文件、核对合成文本并听审。相同音频内容可复用，每个词形仍需单独核对合成文本。

### 重建证据和逐条审批

```sh
python tools/review_textbooks.py --edition <册次ID> --root "<批次目录>"
python tools/review_textbooks.py --edition <册次ID> --root "<批次目录>" --apply
python tools/decide_textbook_review.py --queue <册次ID>
python tools/decide_textbook_review.py --queue <册次ID> --source-only
python tools/decide_textbook_review.py --decisions "<审核决定.json>" --reviewer "<审核人>"
python tools/decide_textbook_review.py --decisions "<审核决定.json>" --reviewer "<审核人>" --apply
```

- 历史文本复核使用 `python tools/decide_textbook_review.py --history "<复核决定.json>" --reviewer "<复核人>"` 预检。只将逐条核对过的记录放入 UTF-8 JSON 数组，保留队列中的册次、单元、页码、来源、指纹、英文、中文和全部义项。明确填写 `state="approved"` 和实际复核依据 `reason`，写回时追加 `--apply`。该入口只更新已可见的历史教材条目的复核说明与复核人。待审、撤回、证据变化、重复决定、原创拓展及例句关联均不能通过此入口放行。
- 历史队列优先显示原行与全部释义中文字不同的词条，再列出多义项。出现 `compare_original_gloss` 时必须查原页，确认无遗漏才可在决定中填写 `raw_confirmed: true`。若是漏义、错行或解析问题，先纠正并重建指纹。标记为 `extension` 的拓展材料单独复核。
- 历史复核遇到 `check_senses` 时按教材原序逐义核对词性、中文释义和对应页码。保留原始 `raw`、`senses` 和已有的 `sense_pages`。逐义核实后在决定中填写 `confirmed_senses`，例如两义都核实后填写 `[1, 2]`。漏义、重复、乱序、页码变动均拒绝。任一义不确定，保留待核状态并隔离有疑点的训练内容。队列优先提示读音和词性变化。文本确认不代替听审。
- 区分连字符复合词、连写词和词组。词头改为单词时，同时核对练习卡片、判分、录音和派生词组。误入词组训练的单词须以 `not_a_phrase` 停用。
- 双栏词表先核页首、页尾和左右栏交界处。相邻栏开头的数字可能属于前栏页码。跨栏续文需看原页，不自动拼接。分义编号和页码分开处理，像 `colour` 这样分义引用不同页的词需按顺序保留 `sense_pages`。检查斜线并列的共用成分、并列词性和另起一行的完整词组。
- 补回漏行时使用 `course_restored_entries.tsv`，逐行填写册次、原词条数、锚点序号、锚点词、PDF 页、词头、中文，可选填栏号与课文印刷页。按清单末尾追加，保留旧编号。无关卡归属的补录项标为 `awaiting_lesson`，不产生例句关联。逐项编排后重新核对证据、关卡和音频。
- 确认来源有冲突时，在 `course_source_holds.tsv` 记录 ID、当前指纹和待核原因，同时检查派生词组和例句。重建并同步后确认对应条目为 `pending`，且从可用索引消失。修订证据后必须重新审核。原指纹未变时，先核实并解决扣留原因，避免仅改审核说明就放行。
- 按原页检查词性标记缺失的词组，特别留意换行后继续列出的释义。核对词头音标时，区分各词性的读音、变形、复数词尾、别名和缩写音标。只有局部读音时保留原书注释，整词音标留空。补义或调整顺序后逐项重审已有关联，核实 `sense_no`，保留未决项。
- 普通队列列出待审项，`--source-only` 单列历史上只有来源校验记录的已发布内容。新证据和变更过的证据重新待审。已撤回证据不能借用旧指纹。
- 决定文件为 UTF-8 JSON 数组。每项有 `id`、`fingerprint`、`state`、`reason`。先审词条，再审原句，最后审关联。已有句子的关联另填 `target_id`、`sense_no`。新候选句须填写 `zh` 和非空 `bindings`，用词条 ID 映射具体义项编号。不得把队列整批改为通过。
- `review_textbooks.py --apply` 只同步证据。审核决定提交时再次核对指纹和发布可见性。原创复核与原句词组摘录分别走 [独立复核流程](../README.md#原创教学例句) 和 `review_course_phrases.py`。

## 4. 发布验收与复查

```sh
python tools/audit_textbook_integrity.py --root "<批次目录>" --edition <册次ID> --require-signoff
python tools/verify_course_assets.py --edition <册次ID>
python tools/audit_textbook_integrity.py --pilot-pdfs "<历史试点PDF目录>" --inspect-pdf
python tools/course_quality_goals.py --pilot-pdfs "<历史试点PDF目录>"
python tools/audit_course_release.py --mysql-config instance/deci.ini
```

- 新册使用 `--require-signoff`。普通核验对账源文件、词条、发布状态、关联、录音文本与原创审核。严格模式另把仅做过来源校验的旧记录计作未完成。全库运行时省略 `--edition`，把采集批次保存在 `instance/textbook-batch-*`，另提供历史试点原 PDF。严格模式通过仍需核实审核意见的实际内容。
- `--inspect-pdf` 逐页输出 PDF 解析警告及受影响的已发布记录数，单独统计在 `pdf_warning_pages` 和 `pdf_warning_references`。即使 `issues` 为 0，仍要用另一种阅读器交叉检查警告页，并对无法定位的内容回查扫描图。原页与 OCR 不一致时，先把准确的整句按 PDF 摘要和页码记入 `course_page_transcripts.tsv`，旧句与新句的对应关系记入 `course_sentence_errata.tsv`。同时重新核对派生词组、录音和引用的原句指纹，旧短句不得重新发布。
- 同一词头不同词性可能有不同读音。严格验收将原行多组音标与词性标记列入 `printed_audio_variants`，将同词跨册存在相同词性组合的其他疑点列入 `cross_book_audio`。两项合计为 `requires_sense_audio`。逐册对照原页排除 OCR 误读，确需分读时须分别绑定到义项并核听，当前单录音不能覆盖这些情况。只有一段音频时填写一次已听不能解除限制。
- OSS 校验按文件回读字节数、SHA-256、JPEG 解码、PCM 格式、时长及静音。不能代替听审。验收还需核对每册页数、封面、抽查移动端查词、多义项展示、实际播放和错题复习，测试账号数据回滚。
- 正式训练准入要求已知错误、失效引用、待审内容误入训练、素材校验失败均为 0，教材原句溯源率 100%。候选未审可以保留在隔离区。缺素材的玩法保持关闭。核心词覆盖、高频词分义项覆盖和重点词双例句另用 `course_quality_goals.py --strict` 连同上述试点参数检查，分母包括未发布的核心词，禁止删词提高覆盖率。
- 发现错误立即撤回受影响项及其关联，复核错误来源，横查同页、同模板和同批次。按原值登记 `course_errata.tsv`，人工读图转写登记 `course_source_readings.tsv`，补回漏词使用 `course_restored_entries.tsv`。保留原始证据、词条 ID 与学习进度。同步查词、录音、派生词组、题面、选项、答案和例句指纹。补回归测试后，从证据重建开始重跑，重新审核后才能恢复训练。

## 5. 上线前的教学验收

正式上线按全库验收。历史来源校验未复核、原页证据不全、录音未听审、原句无法追溯、正式题目用到未确认素材，以及任意校验失败都会阻断上线。待审内容须与正式训练隔离。覆盖率单独统计，不能抵消内容错误。

1. 保留原始 PDF 和采集包。目录改名时，将包含移位原件和历史试点教材的目录传给 `--pilot-pdfs`。原路径失效后按完整 SHA-256 查找，禁止按相似文件名替换或重写旧采集包。
2. 在受控环境导出终审清单，逐条核对原文、义项、音标与实际音频。清单中的 `bindings` 会列出关联词头、词形、具体义项编号及释义，必须逐一核实。检查词性不同的重音、缩略词、专名、多词表达、截音和串音。即使共用一段音频，也要分别核对使用语境。审核人如实填写 `reviewer`、`reason`，在确认后分别设置 `text_checked`、`heard` 为布尔值 `true`。有疑问保留未确认状态。自动复核、试听脚本和文件完整性检查都不能代签。
3. 使用与生产相同的得词数据库、OSS 配置和应用签名密钥预检。验收工具只读 MySQL，检查全部册次、原页、例句和义项关联、游戏、清单与 OSS 实物。签发前重新核对全库指纹，期间数据若有变更须重验。

```sh
python tools/verify_teaching_release.py --queue "<项目外的新清单.jsonl>"
python tools/verify_teaching_release.py --pilot-pdfs "<原件目录>" --decisions "<已核对的清单.jsonl>"
python tools/verify_teaching_release.py --pilot-pdfs "<原件目录>" --decisions "<已核对的清单.jsonl>" --issue
```

4. 仅最后一条命令全部通过才签发 `instance/teaching-release.json`。清单和凭证均不提交仓库。生产部署使用 `DECI_ENV=production`，Waitress 和 Gunicorn 启动时校验凭证、签名和数据库内容。直接加载 Flask 应用时首次请求也要校验，未通过仅保留存活探针，业务和就绪探针返回 503。开发环境只用于内部复核。
5. 验收凭证按进程缓存核验结果，运行中不逐请求扫描数据库。变更已验收教材或发现争议时，先在所有实例撤下凭证并停止对外服务，再撤回受影响的内容和关联，修订后全库重验、重新签发并重启。仅运行预检不会更改已有凭证。严禁在已验收实例上直接热改教学数据。

## 复核原页、读音和听力选项

- 单行、左右分栏和上下续行分别核对。用原图确定词头空格、词性和释义边界，保留完整词条，对照正文核查多词表达。不得靠去空格后的相等关系确认拼写。教材简释只在特定上下文成立时，暂停脱离语境的训练并检查同册词条与词组两条路径。
- 例句必须沿原文回看上一行及前后句。逗号后恰好以大写字母开头的片段，可能丢了时间、条件或让步等内容。先核完整句，再按实际情节判断译文。修订时重验录音和每条词句关联。
- 录音错读或存疑时，按 SHA-256 跨册排查，把受影响记录分别标注为“错读重录”或“尾音复核”。原音只供对照。新录音必须匹配具体词性、义项和发音方案，禁止按拼写对整批同形词替换。
- 用 `python tools/prepare_sense_audio.py --verify --output instance/sense-listening.html` 只读检验已有草稿，打开“原音与重录对照”逐义核听。新增草稿使用 `--apply` 写入私有 OSS 与待审表。听审页的本机记录和导出文件都不构成发布签核。
- 用 `python tools/prepare_sense_audio.py --extensions --output instance/extension-listening.html` 导出原创拓展复核页。逐个回读不同教材的录音文件，只有音频字节相同才共用播放数据。每条复核仍按各自的记录、证据指纹和音频指纹保留。不得将原创拓展标成教材原句，也不能把一条记录的判断自动复制到其他册次。
- 原创拓展首次导入默认待独立复核。检查同册已审词条，按原页拆分后的实际义项选择，禁止用旧表的合并释义、其他册次或拼写相同的词条代替。没有对应义项、译文添加原文未说明的信息时，先修订或补证。题量不足时隐藏受影响的玩法，禁止调用未审拓展补题。
- 独立审核人核对英文、译文和复用条件，逐条听完录音并选择教材义项。在审核决定中填写准确的 `en`、`zh`、`heard_sha256` 和所选的 `anchor_id`、`anchor_fingerprint`、`anchor_sense`、`anchor_meaning`，明确确认 `text_checked` 和 `independent_review`。工具只检查这些声明和证据的一致性，审核身份仍须由负责人核实。离线页导出的听审草稿不可直接作为审核决定。
- 对并列结构和语境录音，复听整段并逐一核对可替换成分、人称、词尾和重音。`context_demo` 保留教材原文、展开读法、原录音指纹和独立的待审录音。对照原音禁止通过。一个声音对应多个义项时分别记录判断。仅用于核对的改读不得自动写回教材。
- 曾经出现错读或尾音存疑的词头，在替换正式资产并重新编译后，需要核对新指纹内的 `review_audio_sha256`。审核决定必须给出与实际音频一致的 `heard_sha256` 和逐项确认的 `confirmed_senses`。当前仍隔离的原件不可直接批准。

- 复核时重新打开来源哈希一致的 PDF。文字层和旧 OCR 可能共享同一处错误。逐行比较词头、重音符号、词性、所有释义和例句。遇到换栏或换页，连同下一栏或下一页首行比对，在复核理由写明两处物理页码。题干删改过任何实词，即使语法通顺，也不得作为教材原句。
- 复核记录仅覆盖所核对的项目。只核文字时注明未听审。独立听审按义项核对词形、重音、音标与实际录音。文件能解码、合成输入一致、沿用旧审核结论，均不能替代听审。曾经错读的同形词还须检查其他教材复用相同 SHA-256 的录音。
- 发现错配后将词条、原句和关联关系退回待审，保留原始证据。将受影响的记录 ID、证据指纹及原因登记到 `tools/course_source_holds.tsv`，用 `tools/course_errata.tsv` 保存已核实的勘误。变更后重新编译并核对题卡、反馈和关联。修正文本并不会自动批准新版本。
- 相同录音若对应同一册内的多个答案，须排除互为干扰项的组合并补充必要的听写提示。全册检查发现未处理的同音冲突会阻止验收。最终清单不得含重复字段、仅核文本的审核人或未听审的说明。
