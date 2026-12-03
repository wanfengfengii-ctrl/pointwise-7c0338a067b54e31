# 社区易读讲义印房

社区夜校的公益讲师为低视力成人准备大字讲义。编排员按课上阅读路线分张，印务核对讲义整册，发页员按固定印次交付，课堂助手用实领纸册核对印刷指引。旧纸上写的页标即使在新印次被复用，仍按旧纸的原印次查读。

## 运行

使用 Python 3.11 标准库。工作目录为项目根目录。

```text
python3 -B -m desk.http_service --db workshop.sqlite3 --port 8000
python3 -B check_project.py
python3 -B -m tests.test_workshop_day
```

回归入口由运行平台提供，发现 `tests` 包内的完整 `test_*.py` 套件。演示使用独立临时库和实际本机 HTTP 请求，核对样例里的两次交稿、编排、签印、领用复领和分册查读。只有断言通过才输出实测场景，断言失败退出非零。

服务绑定 `127.0.0.1`。`--role press` 建立交稿、排样和签印回查监听，`--role desk` 建立领用和纸册查读监听。默认 `all`。分开监听可共用同一个本机 SQLite 文件。印务监听停下后，发页端可继续使用库中已经签发的印次。重启时初始化补齐表和索引，保留原有业务记录。`GET` 引用入口会保存一次成功查读记录。

讲读勘误流程使用印务库与课堂库两个独立 SQLite 文件，经 HTTP 转交勘误件与结清件；课堂台启动时可用 `--lesson-scope OLD_IMPRESSION_ID REFERENCE_ID` 固定本班范围（重开沿用库内范围），`--lesson-policy retain_old|switch_new` 公布全班口径（默认 `retain_old`，即启用前已备未结的单首次实交仍用旧读法；`switch_new` 表示该类旧待单启用后首次实交改用新版）。完整契约见 `CORRECTIONS.md`，端到端样例见 `examples/correction_day.py --full`。

## 工作流程

1. 讲师提交按授课次序排列的段落和跨段指引。每次提交形成独立固定稿次。沿用段落 ID 表示同一教学段落的身份。
2. 编排员报入有序具名页位和各页成员。每个段落在该校样恰有一处，允许空页。
3. 校样按稿次段序排列各页的正文，从标记 1 起在每页独立编号，把每笔引用的两端段落投影到页位和页标。引用号在稿次内唯一，同源多笔逐笔保留。等价的分页归属产生同样的印页和投影，每次排样可分配新校样号。
4. 印务使用固定稿次独立核对校样的页序、覆盖、正文、页标及坐标实际指向的段落。通过后持久保存冻结印次、来源和预检结果。
5. 发页员按已签印次办理领用，纸册号和领用首执一同提交。
6. 发领回应遗失时，原样重投原领用请求。服务返回同一纸册和首执。领用请求号与读者号、印次号绑定。
7. 课堂助手凭纸册号查册，再按引用号查询源页标、目标页标、目标段落及实际出处。
8. 另一版签印并发出后，新旧读者仍各自按其纸册的冻结印次回查。

## JSON 接口

| 请求 | 输入 | 成功应答 |
| --- | --- | --- |
| `POST /drafts` | `paragraphs` 为 `{id,text}` 数组，`references` 为 `{id,source,target}` 数组，两端填段落 ID | 201，稿次 `id` 及有序内容 |
| `POST /proofs` | `draft_id`，`pages` 为 `{slot,paragraph_ids}` 数组 | 201，校样 `id`、`draft_id`、`plan`、带正文和整数 `marker` 的 `pages` 及 `references` |
| `POST /impressions` | `proof_id`、`request_id` | 201，印次 `id`、印务来源 `request_id`、`edition` 及 `preflight`。每次成功签印建立独立印次，印务请求号记作来源 |
| `GET /impressions/{id}` | 固定印次号 | 200，签印时的冻结记录。`edition` 含 `proof_id`、`draft_id`、页和引用 |
| `POST /issues` | `impression_id`、`reader_id`、`request_id` | 200，`copy_id`、`impression_id` 及 `receipt`。首领和复领使用同一应答形状 |
| `GET /copies/{id}` | 纸册号 | 200，实领印次、旧页与旧引用、稿次及校样出处、读者号与首执 |
| `GET /copies/{id}/references/{ref}` | 纸册号和该册内引用号 | 200，`source`、`target` 坐标，`source_id`、`target_id`、`target_paragraph`、两端 `source_origin` 和 `target_origin` 及 `review_id` |

页位与 ID 用非空字符串，URL 路径中有保留字符时按段编码。引用的 `source` 和 `target` 坐标各含 `slot` 和整数 `marker`。空正文按原文保存，空引用数组合法，空白页用空成员数组表达。请求体为 UTF-8 JSON 对象，上限 1,000,000 字节。

未知资源返回 404。无效稿件或分页返回 422，失败保存前的业务输入不会生成稿次或可印校样。校样预检未通过返回 409，无可领印次。把未签的校样号拿来发页会返回 404。以已成功领用号改投另一读者或印次会返回 409，并保留原纸册和首执。缺少纸册或引用的查读不会新增记录。错误应答含 `error` 字段，数据库错误返回 500 并回滚当前写操作。
