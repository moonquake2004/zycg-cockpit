# ZYCG 采购情报驾驶舱 v2

基于中央政府采购网公告数据重构的新一代采购情报分析项目，修复了原版解析与统计口径缺陷，并采用侧边栏多视图驾驶舱交互架构。

## 目录结构

- `config.py`：统一路径与环境变量配置
- `scripts/parse_detail.py`：增强版详情页解析器（修复万元/元单位误判、更正回写单位错误，新增预算/中标双金额、采购方式、开标时间、终止原因、货物/服务/工程分类）
- `scripts/enrich_db.py`：SQLite 结构化增强与更正公告按项目编号回写
- `scripts/generate_dashboard.py`：生成单文件离线交互看板
- `web/template.html`：多视图驾驶舱前端模板（支持浅色/深色切换、项目生命周期抽屉、CSV 导出）
- `data/`：SQLite 数据库与公告列表索引
- `outputs/`：生成的 `zycg_cockpit.html`

## 快速运行

```bash
python3 scripts/enrich_db.py
python3 scripts/generate_dashboard.py
open outputs/zycg_cockpit.html
```
