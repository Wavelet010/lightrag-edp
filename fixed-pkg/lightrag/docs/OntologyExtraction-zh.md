# OWL/SHACL 约束抽取与图谱 JSON 导出

LightRAG WebUI 的知识图谱页现在支持按工作空间导入 OWL/Turtle 本体和 SHACL
约束。导入后的规范只用于后续文档的实体、数据属性和关系谓词抽取，不会把本体
文件本身当作文档建立索引。

## 在 WebUI 中使用

1. 打开“知识图谱”页。
2. 点击左下角的“导入本体与约束”按钮。
3. 分别选择语义本体文件和 SHACL 约束文件。文件扩展名应为 `.ttl` 或
   `.turtle`，采用 UTF-8 编码，单个文件最大 2 MiB。
4. 点击“导入并启用”。系统会解析 `owl:Class`、`owl:DatatypeProperty`、
   `owl:ObjectProperty` 以及 `sh:NodeShape`/`sh:property` 约束，并为当前工作
   空间保存抽取规范。
5. 此后新处理的文档会自动使用 JSON 抽取模式。模型必须使用本体中声明的类名、
   数据属性名和对象谓词名，并遵循谓词的 domain/range 方向以及 SHACL 的枚举、
   数据类型、基数和数值范围。

已经抽取的旧文档不会自动重跑。需要让旧数据遵循新规范时，应删除并重新导入相应
文档。

## 导出实例化候选 JSON

点击知识图谱页左下角的“导出含证据的图谱 JSON”按钮，会下载当前工作空间的完整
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
