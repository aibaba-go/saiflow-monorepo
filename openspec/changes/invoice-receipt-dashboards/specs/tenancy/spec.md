# Spec Delta

## ADDED Requirements

### Requirement: FR-SYS-211 本组织税号
组织的 owner SHALL 可以在 PC 企业版"组织"页填写、修改或清空本组织税号，用于判断单据方向（FR-REPORT-026）；税号 SHALL 为 13 位数字。填写税号 SHALL NOT 改变企业认证状态。已认证且认证资料有税号的组织 SHALL 使用该税号，且 SHALL NOT 在此修改（FR-SYS-027）；企业认证批准后，认证税号 SHALL 取代原填写的税号。组织没有税号时，三张 Dashboard SHALL 提示填写税号，并向 owner 提供入口。变更 SHALL 记入操作日志。

#### Scenario: AC-FR-SYS-211-01 未认证组织填写
- **GIVEN** 未认证的组织 O，没有税号，Dashboard 显示填写税号的提示
- **WHEN** owner 填写 13 位数字税号并保存
- **THEN** 税号已保存，O 仍为未认证，Dashboard 不再显示该提示，操作日志有一条记录

#### Scenario: AC-FR-SYS-211-02 格式错误与无权限
- **GIVEN** 组织 O 的 owner 与普通成员 M
- **WHEN** owner 填写 12 位数字，M 直接请求修改税号
- **THEN** 两次都被拒绝，O 的税号不变

#### Scenario: AC-FR-SYS-211-03 已认证组织
- **GIVEN** 已认证且认证资料有税号的组织 O
- **WHEN** owner 打开"组织"页
- **THEN** 显示认证税号且不可修改
