# 得词图片管理

后端题面、学习网站、管理后台和微信小程序的产品插图存放在阿里云 OSS 的 `deci/images/` 前缀。对象名由内容的 SHA-256 与格式组成。同内容只存一个对象，更新图片会生成新地址，不覆盖已经发布的对象。

后端使用 `deci/data/oss-images.json`，小程序使用 `app/lib/image-assets.js` 和 `app/lib/image-assets.wxs`。这些文件只保存地址，不含密钥。历史题目里保存的旧静态路径在 API 返回时解析成 OSS HTTPS 地址，数据库、已完成记录和题目 ID 不需要改。游戏录音和用户内容不在本次迁移范围内。

## 上传新的训练图片

1. 将审校通过的 PNG 放在一个项目外的素材目录，使用题包预检生成的图片 ID 命名。使用既有 `[OSS]` 配置文件，不要把访问凭据加入代码库。
2. 在发布工具环境安装 `alibabacloud-oss-v2==1.4.1`。以下命令会逐个用匿名 HTTPS 下载，核对 MIME 类型和完整内容哈希，通过后才更新清单。已有对象不会被覆盖，也不会修改整个 Bucket 的权限。

```powershell
python tools/deci-sync-images.py --config <现有OSS配置文件> --art-source seven=<图片目录> --manifest deci/data/oss-images.json --apply
```

路线听说训练使用 `--art-source depth-audio=<图片目录>`。若浏览器直接访问文件时要求在线预览而非下载，可为 OSS 指定已验证的自定义 HTTPS 域名 `--public-base`。进入网页和小程序使用的是图片内嵌显示。

## 发布前验证

- 确认清单和部署代码同时更新，上传工具通过后再删除工作区的图片副本。
- 在微信小程序后台将当前 OSS HTTPS 域名加入 `downloadFile` 合法域名，在真机抽查主题、底栏、场景和题面图像。开发者工具内的免域名校验不能代替这一步。
- 发布图像类题目前，检查训练题包的图片哈希与清单一致；原有音频仍按本地素材规则核验。
