# 讲读勘误与补发

课堂讲读按一个旧印次的一条指定引用开班。课堂台可在任何勘误登记前备单和实交。课堂服务启动时用 `--lesson-scope OLD_IMPRESSION_ID REFERENCE_ID` 指定本班，重开时沿用该范围。印务用 `press` 角色，课堂用 `desk` 角色并使用独立库。课堂已有本班旧印页和实领册资料。办理人可在两台之间原样转交各自出具的业务件。

勘误指向一份已签新版。旧版和新版须有同一引用号及来源段落 ID，新版的目标段落 ID 须不同。两版可以恰好使用相同页标或正文。普通纸册查读仍按实领印次给出原结果。

## JSON 接口

| 办理端及请求 | 请求体 | 成功返回 |
| --- | --- | --- |
| 印务 `POST /corrections` | `request_id`、`old_impression_id`、`reference_id`、`new_impression_id` | 201，含 `correction_id` 的可转交勘误件，给出固定的新旧指引 |
| 课堂 `POST /lesson-corrections/install` | 印务返回的勘误件 | 200，含 `correction_id` 的课堂启用执 |
| 课堂 `POST /lesson-reads` | `request_id`、`copy_id`、`reference_id` | 201，`read_id`。只受理本班实领旧册的指定引用，备单不交正文 |
| 课堂 `POST /lesson-reads/{id}/finish` | `outcome` 为 `delivered` 或 `unused` | 200，`read_id`、`copy_id`、`reference_id` 和成立的 `outcome`。实交时另有 `receipt` |
| 课堂 `GET /lesson-reads/{id}` | 无 | 200，备单时返回 `read_id`、`copy_id`、`reference_id` 和 `outcome: null`，已结束时返回原终局。回查不产生实交 |
| 课堂 `GET /lesson-corrections/{id}/closure` | 无 | 200，可转交的课堂结清件。该勘误仍可能产生新的旧交付时返回 202 |
| 印务 `POST /corrections/{id}/close` | `closure` 为课堂结清件，尚未取得时可传 `null` | 200，含 `correction_id`、`closure` 和 `copies` 的固定名单。缺相应结清依据时返回 202 |
| 印务 `GET /corrections/{id}` | 无 | 200，原名单及其结清依据。尚未签出时返回 202 |

实交的 `receipt` 含固定的 `receipt_id`、实际采用的 `impression_id`、`target_id`、`target_text` 及目标坐标 `target`，坐标沿用 `slot` 和整数 `marker`。未用终局不产生实交首执。名单中的 `copies` 每册一项，含 `copy_id` 和 `receipts` 数组，逐笔包含该册所有旧实交的原首执。同一本册的多笔旧实交均须保留，结果不依赖回报抵达顺序。

新版启用后，新备的讲读单可在印务停机时实交新版。启用前备好又未结的单可继续用原号离线实交或交回。服务统一公布一种课堂口径，旧待单可以保留原读法，也可以在启用后首次实交时采用新版。已经实交的首执照原样复领。

印务取得能确认旧交付已经闭合且首执齐备的课堂结清件后，签出逐册补发名单。只备、交回未用及实交新版均不计。只能交新版的待单不挡签出。结清件须能与所办勘误及本班旧交付对应，名单签出后仍可连同原依据回查。

登记和备单以各自的 `request_id` 复领，启用和结案以 `correction_id` 复领，实交或交回以 `read_id` 复领。成功失答或重开后同号同参返回原结果。待核无名单，可补据重投。成功后改参、串件、失格或要求相反终局返回 409，未知资源号返回 404，无效字段返回 422。路径参数和既有 HTTP 错误格式沿用印房接口。

## 样例

`examples/correction_day.py` 提供两本印次及甲、乙、丙各一册的样例。旧版 A 的引用 r 指到 X，新版指到 Y。两版目标都是第 2 页标记 1，正文都是「练习」。样例只初始化原有印务和发领记录。

甲切换前实交 X，成功应答丢失。乙在切换前只备单。启用新版后，印务停机时丙仍可新办并实交 Y。乙交回未用时，取得完整结清件后的名单只列甲的册和甲的旧首执。若乙改为实交，按课堂公布的口径核对。乙仍能交 X 时，乙未结须待核，乙实交后也应列乙。乙只能交 Y 且其余依据齐备时，印务可以先签出只列甲的名单，乙之后实交 Y 不改变原名单。原纸面引用入口仍从甲的旧册查得 X。
