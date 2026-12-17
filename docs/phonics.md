# 得词自然拼读词库

首页「自然拼读」沿用当前教材。可选全册或单个单元，再按发音规则筛选。选定范围内的单词按教材顺序连续学习，同一拼写只出现一次。词卡支持前后切换和直接选词。听音辨词与听音拼词可随时退出，完成至少一词后可以提前查看小结。只有一个可区分读音时，听音辨词改为听词选首字母。基础发音保留五种短元音分类。

本机按账号和教材记住上次选择的单元和规则。每个范围分别保存阅读位置、辨词与拼词的答题进度和首答结果。词表更新后，按词条 ID 找回阅读位置。如果已答题目的顺序发生变化，重新开始该项练习。已练过的单词仍沿用原来的按册同步记录。

## 入库与更新

在 deci_manage 的环境中运行。首次升级已有 MySQL 库时先试算，确认连接和统计后建表补建。新建库的 course-mysql-init 已包含四张表。

```powershell
.\.venv\Scripts\python.exe -m flask --app app:create_app course-phonics
.\.venv\Scripts\python.exe -m flask --app app:create_app course-phonics --apply
```

教材导入、补录、勘误和整词发音修复会在写入事务中调用 `sync_edition`。新接入的导入器也应在词形、音标写入后、提交前调用该函数。正常重跑不会改写相同版本的已有方案。规则或词典变动时更新 `deci/phonics.py` 的 VERSION 并运行补建，人工批准或拒绝的方案会保留。历史方案不删除，当前词形和发音版本决定可用的方案。

| 表 | 用途 |
| --- | --- |
| deci_phonics_rule | 规则名称及难度 |
| deci_phoneme | 音素、IPA、分包音频键和发音提示 |
| deci_word_phonics | 按拼写、原始 IPA、语种和发音版本共享方案，保存生成版本、审核状态和原因 |
| deci_phonics_segment | 拼读顺序、字母位置、字母组合、规则和有序音素列表 |

统计中 forms 是教材词汇主词形数，shared_plans 是去重方案数。status 按词形计数，reasons 按待审核方案计数。接口另行检查教材开放状态、逐词发布审核、整词音频引用和拼读方案完整性，同一单元相同方案只返回一次。

## 审核

```powershell
.\.venv\Scripts\python.exe -m flask --app app:create_app course-phonics --book bjpress-en-grade3a-2024-ed1 --pending instance/phonics-pending.json
.\.venv\Scripts\python.exe -m flask --app app:create_app course-phonics --apply --review instance/phonics-reviewed.json
```

导出路径使用新文件名。待审记录的 forms 字段列出教材 ID 和原词形 ID。复核教材原文、释义、音标和整词音频后，将有结论的记录组成 JSON 数组。复核结果会被所有引用同一方案的教材共享。提交前核对其他教材中的实际读音，可不指定 --book 导出全部引用。

- ambiguous 表示存在多个读音。缺少词形级发音依据时，先在源教材中核定对应含义及发音，补录或修订 deci_form_phonetic，再运行补建，禁止为所有同形词直接指定一种读法。
- missing_ipa 表示教材和离线词典均缺少可用读音。unsupported_ipa 或 pronunciation_conflict 需要核对音标与录音，修正来源后再生成。
- alignment 表示自动对齐未得到唯一的完整分段。可人工核定位置和音素。
- unsupported_word 表示超出本版 2 至 16 个英文字母的范围。短语和非主词形未进入自动训练。

批准记录应包含 id、status、reviewer、ipa 和 parts。以下展示记录结构，实际使用导出的待审 ID、复核人和对应读音。拒绝时只需 id、reviewer 和 status 为 rejected。

```json
[
  {
    "id": "替换为待审核方案ID",
    "status": "approved",
    "reviewer": "复核人",
    "ipa": "keɪk",
    "parts": [
      {"letter": "c", "positions": [0], "phones": ["k"], "rule": "consonant"},
      {"letter": "a_e", "positions": [1, 3], "phones": ["ei"], "rule": "split"},
      {"letter": "k", "positions": [2], "phones": ["k"], "rule": "consonant"}
    ]
  }
]
```

positions 从 0 开始，所有字母位置必须恰好使用一次。phones 使用 deci_phoneme.id，按播放顺序排列。独立的不发音字母使用 silent 和空数组。音素拼接结果须与规范化 IPA 一致。非法或重复决定会回滚整批写入。

## 服务与资源

公开教材接口为 `GET /deci/v1/course-preview/phonics?book=教材ID`。登录后的 `GET/PUT /deci/v1/me/phonics/{book}` 按账号、教材合并已练方案 ID，沿用既有写入幂等键。只保存学习进度，不提交录音，不改变主教材通关、金币或配额。

部署时同时更新后端、四张表和小程序分包，确保 apiBase 指向已加载新接口的同一服务。本地开发工具未显式配置 apiBase 且 9005 缺少公开接口时，仅公开词表和配套音频可使用项目默认 9004。登录请求和进度写入始终留在登录服务，同步失败保留本机记录，可在学习记录页重试。真机需配置可访问的 HTTPS 服务。

音素文件使用小程序 `app/phonics/audio/ph-*.mp3`，整词音频复用教材素材。离线词典随服务保存于 `deci/phonics_cmu.json.gz`，授权声明见同目录 cmudict.LICENSE。使用项目的 .tools/cmudict.dict 原始快照，在后端根目录运行 `python -m tools.build_phonics_lexicon` 可以重新生成。
