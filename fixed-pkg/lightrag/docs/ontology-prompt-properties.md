# 本体与抽取提示词上传、属性持久化及导出

以 main 为基础；不要把 new 的旧 SHACL 抽取实现合并回来。

- 文档管理页选择 TTL 与提示词文件，提交后按工作空间保存。支持 DOCX、TXT、Markdown、YAML、JSON、CSV 等文本文件（旧版 .doc 请另存为 .docx）。每次上传必须同时提供二者；最大分别 2 MiB，提示词解析后最多 30,000 字符。
- 本体模式采用 main 的 YAML 模板、完整本体约束、用户上传提示词和 JSON 输出；先校验类型、属性名/数据类型、关系方向及证据再入库。默认模式不注入提示词。上传提示词不具备覆盖本体约束的权限；无法保证模型理解所有自然语言要求。
- 属性、原始本体类、关系谓词方向、证据和置信度保存为图数据库的 JSON 字符串属性，不依赖模型响应缓存。属性冲突保留各来源断言，展示值按置信度选择；补充抽取合并属性而非单纯比较描述长度。
- 图谱页面点击实体/关系可查看本体属性和各条来源断言。文档页面“下载本体实例”使用 /graph/export?format=ontology，仅导出持久化的本体实体和关系，字段参考 new 的 schemaVersion/sourceEntityId/sourceRelationId/assertions 结构，ontology 固定为 null（兼容导入接口），evidence 只包含实例引用的来源文本块，不携带本体定义及提示词。通用 simple/full 导出仍兼容默认模式和旧图谱。
- 历史文档如果没有持久化断言，需要备份后重新导入并用本体模式处理，才能在新导出中出现。不要删除生产数据测试。
- 旧图谱内部仍以名字作为节点标识，图谱后端仍聚合无向边；导出还原已记录方向，已记录两端类型，可恢复同名不同类型的关系；缺少类型且存在歧义时不猜测。
- 离线部署需重新构建 WebUI（bun install --frozen-lockfile / bun run build，使用已准备的离线依赖），然后将产物部署到 lightrag/api/webui，重启对应服务。只改 Python 不会更新浏览器中的静态界面。
- 回归测试：在 fixed-pkg/lightrag 下运行 pytest tests/edp/test_ontology_ttl_only.py tests/edp/test_ontology_upload_persistence.py tests/edp/test_ontology_export.py。再手工分别上传本体模式、默认模式文档，重启后检查图谱和下载。
