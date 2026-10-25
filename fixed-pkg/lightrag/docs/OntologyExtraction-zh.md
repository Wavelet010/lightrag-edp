# OWL/SHACL 约束抽取与图谱 JSON 导出

LightRAG WebUI 的知识图谱页现在支持按工作空间导入 OWL/Turtle 本体和 SHACL
约束。导入后的规范只用于后续文档的实体、数据属性和关系谓词抽取，不会把本体
文件本身当作文档建立索引。

## 在 WebUI 中使用

1. 打开“文件”页。
2. 点击文档工具栏中的“本体规范”按钮。
3. 分别选择语义本体文件和 SHACL 约束文件。文件扩展名应为 `.ttl` 或
   `.turtle`，采用 UTF-8 编码，单个文件最大 2 MiB。
4. 点击“导入并启用”。系统会解析 `owl:Class`、`owl:DatatypeProperty`、
   `owl:ObjectProperty` 以及 `sh:NodeShape`/`sh:property` 约束，并为当前工作
   空间保存抽取规范。
5. 打开上传窗口并选择文件后，在“图谱抽取方式”中选择“按本体规范抽取”，然后
   点击“开始上传”。模型将使用 JSON 抽取模式，并且必须使用本体中声明的类名、
   数据属性名和对象谓词名，遵循谓词的 domain/range 方向以及 SHACL 的枚举、
   数据类型、基数和数值范围。

“默认 LightRAG 抽取”仍是每次上传的默认选项，即使当前工作空间已导入本体也不会
自动改变原有抽取行为。本体模式只对本次明确选择它的上传生效；该选择会记录在文档
元数据的 `extraction_mode` 字段中。

已经抽取的旧文档不会自动重跑。需要让旧数据遵循新规范时，应删除并重新导入相应
文档。

## 导出实例化候选 JSON

点击文件页工具栏中的“下载图谱 JSON”按钮，会下载当前工作空间的完整
图谱，而不是只导出画布中受最大节点数限制的子图。主要字段如下：

- `ontology`：当前本体编译结果，包括类、数据属性、关系谓词和 SHACL 约束；
- `entities`：聚合后的图实体、原始图属性，以及从抽取缓存恢复的逐条实体断言；
- `relations`：优先输出保留原始方向和本体谓词的逐条关系候选；原始抽取缓存不可用
  时输出 `AGGREGATED_UNDIRECTED_EDGE` 作为安全回退；
- `evidence`：关系和实体引用的原文分块、文件路径、文档 ID、分块序号及原始属性；
- `schemaConforms` / `schemaViolations`：谓词是否与当前本体的 domain/range 对齐；
- `sourceChunkIds`：实体或关系与 `evidence[].chunkId` 之间的稳定关联。

`SCHEMA_ALIGNED` 只表示谓词和方向符合本体结构，不代表相关事实已经过人工核验。

## API

所有接口沿用 LightRAG 的现有鉴权方式。

### 查询当前规范

```http
GET /ontology
```

### 导入或替换规范

```http
POST /ontology/import
Content-Type: multipart/form-data

ontology=<OWL Turtle 文件>
shapes=<SHACL Turtle 文件>
```

流水线忙碌时返回 `409`；文件或 Turtle 结构无效时返回 `400`/`422`。

### 停用规范

```http
DELETE /ontology
```

### 下载完整图谱

```http
GET /graph/export
Accept: application/json
```

响应带有 `Content-Disposition: attachment`，文件名包含当前工作空间名称。

### 上传时选择抽取方式

文件上传接口新增 multipart 字段：

```text
extraction_mode=default   # 默认，保留 LightRAG 原有抽取方式
extraction_mode=ontology  # 使用当前工作空间已导入的本体/SHACL 规范
```

`POST /documents/text` 和 `POST /documents/texts` 的 JSON 请求也支持同名字段。选择
`ontology` 但当前工作空间没有有效本体时，接口会同步返回 `409`，不会把文档放入后台
处理队列。
