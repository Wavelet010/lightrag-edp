# 本体实例抽取专用模式（P0 / P1）

本分支替换原 RAG 图谱抽取链路。部署于新的独立目录，避免影响原服务。旧版 GraphML 数据未迁移，请保留备份并重新上传文档。

## 新流程
- 上传 TTL 与 DOCX/TXT 等提示词。RDFLib 正式解析 Turtle，支持具名类继承、明确的属性和关系约束；不支持的 OWL 构造报告错误，不执行完整 OWL 推理。枚举成员须在 TTL 中显式声明才可程序校验。
- 先抽实体及属性，每个属性含原文证据及模型置信度。再在相邻文本块范围使用程序生成的实例 ID 抽取有向关系与补充属性，不按名称强制合并。实例 ID 依据本体类 URI + 验证后的主键，缺主键保留候选独立身份。
- JSON 格式错误最多重试三次；按 Token 预算或密集记录数量拆分；保存拒绝记录数。自然语言证据核对只做可验证的字面检查，不能保证所有语义正确。属性未抽取到不补造。
- SQLite 保存完整文档快照；图谱和 V2/简洁 JSON 都从同一事务读取。删除文档清除本身快照；更换配置前需清空原文档及失败任务。
- 查询和 Ollama chat 路由关闭，原检索向量写入不再执行。禁止向量语义分块。旧 RAG 向量与无向图后端替换为无状态兼容存储（OntologyNullVectorStorage / OntologyNullGraphStorage），不会创建向量或 GraphML 文件；意外写入将显式报错。保留文档解析、状态与分块。
- WebUI 两页，图谱以稳定实例 ID 展示多个有向谓词及证据，默认局部 40 节点，可搜索。旧图谱编辑路由不再注册。导出 V2 包含 ontology:null、实体、关系和被引用的证据（不包含本体定义/提示词）。

## 制作与部署
在可联网构建机，仓库 fixed-pkg 下运行：

    docker build -t lightrag-ontology:latest -f Dockerfile ./lightrag
    docker save -o lightrag-ontology.tar lightrag-ontology:latest

本次新增 RDFLib，必须构建新镜像，旧的 lightrag-base 镜像不能假定已经包含依赖。将镜像 tar 放入新部署目录 fixed-pkg/images 下，连同源码上传到离线服务器。镜像架构须与目标服务器一致。新 Compose 仅启动 LightRAG。只安装 .[api]，不再安装 offline-storage/offline-llm 或 Rust。

.env 保留实际 LLM 及必要文档解析模型配置。第二套示例：
    
    COMPOSE_PROJECT_NAME=lightrag-edp-ontology
    LIGHTRAG_CONTAINER_NAME=lightrag-edp-original
    LIGHTRAG_HOST_PORT=9622
    LLM_BINDING=openai
    # LLM_BINDING_HOST / LLM_BINDING_API_KEY / LLM_MODEL 按真实服务配置

    chmod +x deploy.sh
    ./deploy.sh
    docker compose -f docker-compose.deploy.yml logs -f lightrag

访问 http://服务器IP:9622/webui。初次上传本体和提示词，之后上传测试文档。数据新目录 data/ontology_storage、data/ontology_inputs，旧目录不会自动删除。

## 并发与图谱

- ONTOLOGY_EXTRACT_CONCURRENCY 默认 3（最大 16），受模型角色并发上限限制。两阶段顺序，阶段内有界并发；失败时取消同阶段任务并清理，成功结果依原文顺序合并。
- Sigma/Graphology 有向多重图、Web Worker ForceAtlas2，拖拽缩放、全库类型/关系/来源筛选和服务端分页。
- 图谱后端仍从 SQLite 文档快照全量聚合；大量文档的响应性能需通过规范化实例索引优化。

## 测试
在项目环境执行 pytest tests/edp/test_ontology_store.py tests/edp/test_ontology_ttl_only.py tests/edp/test_ontology_schema.py。重新构建前端并做真实模型抽取、重启、删除、导出及 ontology-platform 导入联调。尚未验证真实运行环境。
