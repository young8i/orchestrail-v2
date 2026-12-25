# Orchestrail V2

研发人员用一张任务单修复缺陷，或实现可独立验收的小需求。**谁创建任务，谁负责到验收。** 多人可以在同一项目中并行推进自己的任务。

- 第一次看产品，读[一张任务单如何交付](docs/product/core-workflow.md)与[整合版 PRD](docs/product/orchestrail-v2-prd.md)。
- 本地运行 V2-1 只读任务工作区与测试：`uv sync && uv run pytest -v`，启动服务 `uv run uvicorn orchestrail_v2.api.app:app --reload`（访问 `http://127.0.0.1:8000`）。
- 查已确认的要求，读[产品决策](docs/decisions/architecture-decisions.md)和[自动化测试与验收需求](docs/product/orchestrail-v2-automated-testing.md)。

[实施状态](IMPLEMENTATION_STATE.md) · [文档目录](docs/README.md) · [工作区约定](AGENTS.md)
