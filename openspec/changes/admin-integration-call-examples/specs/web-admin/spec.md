# Spec Delta

## MODIFIED Requirements

### Requirement: FR-SYS-064 组织管理
admin SHALL 可以查看组织列表（租户 ID、名称、状态、企业认证状态、成员人数、成立时间），并按名称查找。租户 ID SHALL 展示该组织真实的 `tenant_id`，不得使用列表序号或其他标识替代；成员人数 SHALL 展示现有 `member_count`，包括 0，沿用未移除成员的统计，不包含待接受邀请，不改为已占席位或成员上限。新增列 SHALL 保留既有名称搜索、详情跳转与分页，列标题遵循 FR-SYS-062 的中文/英文要求。在组织详情中，admin SHALL 可以：
- 修改名称、联系电话与地址；
- 停用或恢复组织，停用前 SHALL 确认；
- 直接设定或取消企业认证，操作前 SHALL 确认；
- 进入该组织的订阅与预占（FR-SYS-066）。

#### Scenario: AC-FR-SYS-064-01 查找与查看
- **GIVEN** 组织"Siam Tools"与"Bangkok Trading"
- **WHEN** admin 在组织列表中输入"siam"
- **THEN** 只显示"Siam Tools"；打开后显示其资料、状态、认证状态与成员人数

#### Scenario: AC-FR-SYS-064-02 停用与恢复
- **GIVEN** 一个启用中的组织
- **WHEN** admin 点击"停用"并确认，随后点击"恢复"并确认
- **THEN** 状态先变为已停用，再变为启用

#### Scenario: AC-FR-SYS-064-03 修改资料的校验
- **GIVEN** 组织详情
- **WHEN** admin 把名称清空后保存
- **THEN** 名称输入框下显示错误提示，资料不变

#### Scenario: AC-FR-SYS-064-04 真实租户 ID 与成员人数
- **GIVEN** 组织 A 的 `tenant_id=9`、`member_count=3`，组织 B 的 `tenant_id=12`、`member_count=0`，且 A 有一条待接受邀请
- **WHEN** admin 查看组织列表
- **THEN** A 行显示租户 ID 9、成员人数 3，B 行显示租户 ID 12、成员人数 0；不使用行号、不把邀请计入当前成员，也不重复新增同义成员列

#### Scenario: AC-FR-SYS-064-05 搜索、分页与语言保持一致
- **GIVEN** 组织列表跨多页，admin 分别使用中文和英文界面
- **WHEN** admin 按名称搜索、清除搜索并翻页，再点击某组织名称
- **THEN** 租户 ID 与成员人数始终对应当前行的真实组织，搜索与分页行为不变，详情仍打开该行租户；新列标题按当前语言显示，原名称、状态、认证状态与成立时间列仍可查看
