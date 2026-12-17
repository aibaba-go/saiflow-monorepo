# web-pc Spec Delta

## MODIFIED Requirements

### Requirement: FR-SYS-128 识别状态
"上传"页 SHALL 有"识别状态"列表，按建立时间从新到旧显示当前租户中本人可见的、识别中、模板匹配中与识别失败的任务（最多 20 条）。每条 SHALL 显示文件名、阶段与进度（步骤与页数）：
- 识别中的任务 SHALL 可以取消（先确认）；
- 识别失败的任务 SHALL 显示原因，并提供"重新识别"。原因 SHALL 按 FR-OCR-029 的原因代码以当前界面语言（en/th/zh）显示，并说明下一步可以怎么做；遇到未知代码时 SHALL 显示通用原因，SHALL NOT 显示原始代码或厂商代码；
- 任务进入待核验后 SHALL 从列表中移出，并提示"识别完成"与"去核验"入口。

列表 SHALL 在有未结束的任务时每 3 秒刷新一次。

#### Scenario: AC-FR-SYS-128-01 识别完成
- **GIVEN** 任务 J 正在识别
- **WHEN** J 识别成功并转换为模板结果
- **THEN** J 从识别状态列表中移出，页面提示识别完成，并可以点"去核验"打开 J

#### Scenario: AC-FR-SYS-128-02 失败与重新识别
- **GIVEN** 任务 J 识别失败，原因是引擎超时
- **WHEN** 用户查看识别状态并点"重新识别"
- **THEN** 显示失败原因；建立新任务并重新预占扫描次数

#### Scenario: AC-FR-SYS-128-03 每个原因代码都有当前语言文案
- **GIVEN** 识别失败的任务，错误代码分别为 FR-OCR-029 列出的每一个原因代码
- **WHEN** 用户分别以 en、th、zh 界面查看识别状态
- **THEN** 每个代码显示该语言的专属文案，不显示通用原因；`OCR_UNAVAILABLE` 提示稍后重试，`OCR_FILE_ENCRYPTED` 提示去掉 PDF 密码后重新上传，`OCR_FILE_UNSUPPORTED` 提示换用支持的文件类型或大小

#### Scenario: AC-FR-SYS-128-04 未知代码不外露
- **GIVEN** 识别失败的任务，错误代码为界面不认识的 `SOMETHING_NEW`
- **WHEN** 用户查看识别状态
- **THEN** 显示通用失败原因与"重新识别"，页面不出现 `SOMETHING_NEW`
