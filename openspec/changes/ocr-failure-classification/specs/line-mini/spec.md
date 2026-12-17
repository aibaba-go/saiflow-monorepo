# line-mini Spec Delta

## MODIFIED Requirements

### Requirement: FR-SYS-059 识别进度
识别进度页 SHALL 按"上传""识别""模板匹配"三步显示当前任务所处的步骤与页数。页面 SHALL 定时刷新，直到以下任一情况：
- 进入"待核验"：转到结果页；
- 识别失败：显示原因与"重新识别"。原因 SHALL 按 FR-OCR-029 的原因代码以当前界面语言（en/th/zh）显示，并说明下一步可以怎么做；遇到未知代码时 SHALL 显示通用原因，SHALL NOT 显示原始代码或厂商代码；
- 模板匹配超过 90 秒仍未完成：转到结果页，显示匹配中。

处理中的任务 SHALL 可以取消（先确认）。

#### Scenario: AC-FR-SYS-059-01 完成后进入结果页
- **GIVEN** 任务刚建立
- **WHEN** 识别成功并匹配到 Tax Invoice
- **THEN** 进度依次经过三步，然后进入 Tax Invoice 的结果页

#### Scenario: AC-FR-SYS-059-02 识别失败
- **GIVEN** 任务识别失败
- **WHEN** 进度页刷新
- **THEN** 显示当前语言的失败原因与"重新识别"；扫描次数已退还

#### Scenario: AC-FR-SYS-059-03 每个原因代码都有当前语言文案
- **GIVEN** 识别失败的任务，错误代码分别为 FR-OCR-029 列出的每一个原因代码
- **WHEN** 用户分别以 en、th、zh 界面打开识别进度页或结果页
- **THEN** 每个代码显示该语言的专属文案，不显示通用原因；未知代码显示通用原因，页面不出现原始代码
