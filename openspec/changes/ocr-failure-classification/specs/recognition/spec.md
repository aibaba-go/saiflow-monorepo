# recognition Spec Delta

## MODIFIED Requirements

### Requirement: FR-OCR-021 OCR 引擎与切换
识别 SHALL 按 ocr-settings（FR-SYS-005）的配置调用首选引擎（TextIn 或 Google Document AI OCR）：

- **单份重试与改用备用：** 单份单据在一个引擎上遇到服务层面的失败（超时、连接失败、限流、服务报错、余额不足、凭据或权限无效、处理器不存在等）时，SHALL 退避后重试，直到达到配置的"单据重试次数"。仍失败且配置了备用引擎时，SHALL 改用备用引擎；备用引擎同样按重试次数处理。都失败时，任务失败。
- **不重试的失败：** 内容层面的失败（图片无法识别、参数错误、文件损坏）SHALL NOT 重试，也 SHALL NOT 改用备用引擎；任务直接失败。
- **TextIn 的分类：** TextIn 返回的业务码中，只有文件或内容问题码属于内容层面的失败：40004（参数错误）、40301–40305（图片或文件类型、大小、尺寸、文件未上传）、40422–40425（文件损坏、PDF 设有密码、页码范围、格式）与 40428（Office 转换失败）。TextIn 的其他业务码（包括未写入文档或之后新增的码）以及无法解析的响应 SHALL 按服务层面的失败处理。
- **全局切换：** 首选引擎全局连续的服务层面失败达到"全局切换阈值"时，SHALL 整体改用备用引擎。此后每隔"首选引擎试探间隔"，SHALL 用一个新任务试探首选引擎；试探成功即切回首选。
- **记录：** 每个任务 SHALL 记录实际使用的引擎。
- **未配置：** 引擎的密钥或必需配置没有配置时（Google Document AI OCR 为凭据文件、项目或处理器任一缺失），视为该引擎不可用。

#### Scenario: AC-FR-OCR-021-01 单份改用备用引擎
- **GIVEN** 首选 TextIn、备用 Google Document AI OCR，单据重试次数为 3；TextIn 对任务 J 连续超时
- **WHEN** J 被处理
- **THEN** TextIn 共调用 4 次（首次加 3 次重试）后改用 Google Document AI OCR；J 成功，记录使用的引擎为 Google Document AI OCR

#### Scenario: AC-FR-OCR-021-02 内容失败不重试
- **GIVEN** TextIn 对任务 J 返回"图片无法识别"
- **WHEN** J 被处理
- **THEN** 只调用一次，J 失败，不调用备用引擎，不计入全局连续失败

#### Scenario: AC-FR-OCR-021-03 全局切换与切回
- **GIVEN** 全局切换阈值为 5，试探间隔为 300 秒
- **WHEN** TextIn 连续 5 次服务层面失败
- **THEN** 之后的新任务直接使用 Google Document AI OCR
- **WHEN** 300 秒后新任务到来，TextIn 已恢复
- **THEN** 该任务用 TextIn 试探成功，之后的任务改回 TextIn

#### Scenario: AC-FR-OCR-021-04 没有备用引擎
- **GIVEN** 备用引擎设为"不使用"
- **WHEN** 首选引擎对任务 J 重试达到次数仍失败
- **THEN** J 失败，错误代码表明 OCR 服务不可用，预占被退还

#### Scenario: AC-FR-OCR-021-05 Document AI 首选时的失败分类
- **GIVEN** 首选 Google Document AI OCR、备用 TextIn，单据重试次数为 1
- **WHEN** Document AI 对任务 J 分别返回权限不足（403）、处理器不存在（404）、限流（429）或服务错误（503）
- **THEN** 每种情况下 Document AI 调用 2 次后改用 TextIn，并计入 Document AI 的全局连续失败
- **WHEN** Document AI 对任务 K 返回参数错误（400）
- **THEN** 只调用一次，K 失败，错误代码表明单据无法识别，不调用 TextIn

#### Scenario: AC-FR-OCR-021-06 TextIn 未列明的业务码按服务失败处理
- **GIVEN** 首选 TextIn、备用 Google Document AI OCR，单据重试次数为 1
- **WHEN** TextIn 对任务 J 以 HTTP 200 分别返回业务码 40431（未写入文档）、40003（余额不足）、40101（凭据无效）、50207（部分页面失败）或一个从未见过的码 49999
- **THEN** 每种情况下 TextIn 调用 2 次后改用 Google Document AI OCR，J 成功，记录使用的引擎为 Google Document AI OCR，并计入 TextIn 的全局连续失败

#### Scenario: AC-FR-OCR-021-07 TextIn 文件问题码不重试
- **GIVEN** 首选 TextIn、备用 Google Document AI OCR
- **WHEN** TextIn 对任务 J 分别返回 40004、40302（文件超过大小上限）、40422（文件损坏）或 40423（PDF 设有密码）
- **THEN** 每种情况下只调用一次，J 失败，不调用 Google Document AI OCR，不计入全局连续失败

## ADDED Requirements

### Requirement: FR-OCR-029 识别失败原因代码
识别任务失败时，对外返回的错误代码 SHALL 是以下之一：`OCR_UNAVAILABLE`、`VENDOR_TIMEOUT`、`VENDOR_TRANSPORT`、`OCR_CONTENT_FAILED`、`OCR_FILE_UNSUPPORTED`、`OCR_FILE_CORRUPTED`、`OCR_FILE_ENCRYPTED`、`FILE_MISSING`、`FILE_NOT_READY`、`VENDOR_UNCERTAIN`、`OCR_INTERNAL_ERROR`。厂商的原始代码与消息 SHALL 只保存在任务的内部错误信息中，供运维排查；SHALL NOT 出现在租户可见的接口响应里，也 SHALL NOT 包含凭据、令牌或处理器编号。升级前保存的厂商代码 SHALL 在返回时按同一规则换算为原因代码，存储不改写。

#### Scenario: AC-FR-OCR-029-01 服务失败的原因
- **GIVEN** 首选与备用引擎都对任务 J 发生服务层面的失败
- **WHEN** J 失败
- **THEN** 最后一次失败是超时时，错误代码为 `VENDOR_TIMEOUT`；是连接失败时，为 `VENDOR_TRANSPORT`；其他情况（厂商业务码、限流、服务错误、凭据问题，或没有可用引擎）为 `OCR_UNAVAILABLE`
- **AND** 任务的内部错误信息保留最后一次失败的厂商代码，例如 `TEXTIN_ERROR_40431`

#### Scenario: AC-FR-OCR-029-02 内容失败的原因
- **GIVEN** 任务 J 由引擎识别
- **WHEN** TextIn 分别返回 40301、40302、40303 或 40304
- **THEN** 错误代码为 `OCR_FILE_UNSUPPORTED`
- **WHEN** TextIn 返回 40422 或 40428
- **THEN** 错误代码为 `OCR_FILE_CORRUPTED`
- **WHEN** TextIn 返回 40423
- **THEN** 错误代码为 `OCR_FILE_ENCRYPTED`
- **WHEN** TextIn 返回其他内容问题码（40004、40305、40424、40425），或 Document AI 返回内容层面的失败
- **THEN** 错误代码为 `OCR_CONTENT_FAILED`

#### Scenario: AC-FR-OCR-029-03 系统内部错误
- **GIVEN** 处理任务 J 时出现存储或数据库等意外错误
- **WHEN** J 被结束为失败
- **THEN** 错误代码为 `OCR_INTERNAL_ERROR`，预占被退还

#### Scenario: AC-FR-OCR-029-04 厂商信息不外泄
- **GIVEN** 任务 J 因 TextIn 40431 失败，任务 K 因 Document AI 403 失败
- **WHEN** 租户用户通过任务列表或任务详情接口读取 J 与 K
- **THEN** 响应中两者的错误代码均为 `OCR_UNAVAILABLE`，不含 `TEXTIN_ERROR_`、`DOCAI_ERROR_` 前缀的代码或厂商消息

#### Scenario: AC-FR-OCR-029-05 历史任务按原因代码返回、存储不改写
- **GIVEN** 升级前失败的任务，已保存的错误代码分别为 `TEXTIN_ERROR_40431`、`TEXTIN_ERROR_40423`、`DOCAI_ERROR_403` 与 `WORKER_ERROR`
- **WHEN** 升级后租户用户通过任务接口读取它们
- **THEN** 返回的错误代码分别为 `OCR_UNAVAILABLE`、`OCR_FILE_ENCRYPTED`、`OCR_UNAVAILABLE` 与 `OCR_INTERNAL_ERROR`
- **AND** 数据库中已保存的错误代码不被改写
