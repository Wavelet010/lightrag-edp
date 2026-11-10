# TTL 本体驱动的实体、属性和关系抽取（main 改造方案）

## 1. 功能与模式

本方案在 main 基础上保留 publish 的“本体规范”上传弹窗、逐文档抽取方式下拉框，以及图谱 JSON 下载按钮。

- 仅上传一个 UTF-8 的 `ontology.ttl`（支持 .ttl/.turtle，最大 2 MiB），不上传 SHACL；
- **默认 LightRAG 抽取**：不使用已上传的本体、不加载专用 YAML、使用原来的默认抽取逻辑；
- **本体模式**：读取当前工作空间的本体，将编译出的全部实体类、数据属性、对象关系和用户上传的 TTL 内容作为提示词中的 schema 数据，采用 JSON 格式向抽取模型请求结果；
- 返回 `entities` 和 `relationships`，在**模型抽取后、写入知识图谱前**再次过滤不在本体中的类、属性和关系及不符合 domain/range 的方向；
- 不把本体文本当作文档输入，也不允许将 ontology.ttl 中的类名、实例示例当作证据。

## 2. 具体操作

1. 文件页面点击“本体规范”，上传 `ontology.ttl`，点击“导入并启用”；
2. 上传业务文档，在“图谱抽取方式”中选择“按上传本体抽取”（可随时改回“默认 LightRAG 抽取”）；
3. 等待文档状态为 PROCESSED，然后下载完整图谱 JSON 或简洁 JSON；
4. 本体替换不会自动重跑旧文档。建议删除旧文档再重新上传，以确保候选断言使用同一版模式。

模式选择保存在文档元数据 `extraction_mode` 中，前后端支持单文件和文本接口，处理批次内按文档加载隔离配置。工作空间本体保存在：

```text
$WORKING_DIR/ontology_profiles/<workspace>/
  ontology.ttl
  profile.json
```

## 3. 专用 YAML 提示词

仓库有配置模板 `prompts/ontology_extraction.yml`，主要字段：

```yaml
system_prompt: |-
  本体规范：
  {{ontology_guidance}}
  用户上传的 TTL 原文：
  {{ontology_turtle}}
  ...
user_prompt: |-
  {{heading_context_block}}
  {{input_text}}
continue_prompt: |-
  ...
```

可按项目需求改写整套专用提示词，不能删去前三个必需占位符（system 内的 `ontology_guidance`/`ontology_turtle`、user 内的 `input_text`）。本体模式每次创建处理配置时重新读 YAML，无需为修改文件专门重启 Python 进程，但**已经处理完成的文件需要重新抽取**。

默认配置路径为 `$PROMPT_DIR/ontology_extraction.yml`。也可在 `.env` 中设置：

```env
PROMPT_DIR=/app/data/prompts
ONTOLOGY_EXTRACTION_PROMPT_FILE=/app/data/prompts/ontology_extraction.yml
ONTOLOGY_MAX_PROMPT_CHARS=30000
```

其中最后一项限制 *原始 TTL* 在提示词中的最大字符数。编译后完整模式规则独立注入，不会因原始 TTL 过长而被同一限制截断。若显式指定的 YAML 文件不存在或格式错误，本体模式报错而不悄悄切换成默认模式；未显式指定且 PROMPT_DIR 下的默认 YAML 不存在时，优先读取仓库自带的 `prompts/ontology_extraction.yml`，若仓库模板也不可用才使用内置专用提示词。

### Docker 离线部署

项目的 Docker Compose 默认将宿主机 `./data/prompts` 挂载到容器 `/app/data/prompts`。在已有部署目录中复制模板文件到挂载目录：

```bash
mkdir -p ./data/prompts
cp ./prompts/ontology_extraction.yml ./data/prompts/ontology_extraction.yml
```

请根据实际项目目录调整源文件位置。更新代码或前端需要重新构建镜像/替换离线镜像，**仅编辑已挂载的 YAML 时无需重建镜像**。切换 `.env` 中的提示词文件名需要重启服务才能读取新的环境变量。

## 4. 属性字段与关系结构

本体的数据属性应采用：

```turtle
:Device_deviceId a owl:DatatypeProperty ;
    rdfs:domain :Device ;
    onto:propertyKey "deviceId" ;
    rdfs:range xsd:string .
```

抽取输出使用 `deviceId`，而不是资源名 `Device_deviceId`。若未提供 `onto:propertyKey`，才回退到资源的本地名。关系使用 `owl:ObjectProperty`，并根据 `rdfs:domain`/`rdfs:range` 判断可行性。不在本体中的键与谓词会被过滤，不会写入图谱。

示例：

```json
{
  "entities": [
    {
      "name": "东门摄像机 CAM-4K-001",
      "type": "Device",
      "description": "东门监控摄像机",
      "properties": {
        "deviceId": "D-001",
        "batteryPercent": 88,
        "temperatureC": 31.5
      },
      "evidence": "东门摄像机 CAM-4K-001 编号D-001，电量88%，温度31.5°C。",
      "confidence": 0.96
    }
  ],
  "relationships": [
    {
      "source": "东门摄像机 CAM-4K-001",
      "target": "东门监控区",
      "predicate": "LOCATED_IN",
      "description": "摄像机位于东门监控区",
      "evidence": "东门摄像机 CAM-4K-001 位于东门监控区。",
      "confidence": 0.94
    }
  ]
}
```

上面仅为输出格式示例，不代表模型真的读到了该文本。属性必须由原文支持。

## 5. 下载 JSON

- `GET /graph/export` 或 `GET /graph/export?format=simple`（**默认，界面主下载按钮**）：只导出当前工作空间实际图谱中的 `entities` 和 `relations`，包含实体 `name/type/description/properties/evidence/confidence` 和关系 `source/target/predicate/description/properties/keywords/evidence/confidence/directionStatus`。**不包含** `ontology` 本体定义、`extractionGuidance`、`source` 元数据或 `evidence` 文本块列表。
- `GET /graph/export?format=full`（界面“下载详细结果 JSON”）：顶层同样只有 `entities`、`relations`，额外在每条实体/关系内提供来源文档、chunk ID、实体断言、结构验证信息；同样不再附带本体定义。
- **不根据当前本体类或 `schemaConforms` 隐式过滤图谱节点、关系**：默认抽取的无谓词边、尚未验证方向的边会保留。对于 `directionStatus=UNVERIFIED` 的关系，`source/target` 可能来自存储后端的聚合边排序，不能视作经过本体核实的方向；`predicate=""` 表示没有可靠的本体关系谓词。
- `POST /ontology/import`：multipart/form-data 只要 `ontology` 字段。
- `GET /ontology`：当前工作空间本体与统计。
- `DELETE /ontology`：停用本体。

无论哪个导出格式，`confidence` 仅是大模型自报的置信度，`schemaConforms` 仅表示结构合规，不等于人工证实。对非结构化文本里无法确定的关系不能因为本体允许就推断其存在。

## 6. 需要注意

此版不是完整 OWL reasoner/SHACL 引擎。TTL 编译器支持项目已有的 Turtle 子集（`owl:Class`、`owl:DatatypeProperty`、`owl:ObjectProperty`、常见 `rdfs:domain/range` 和 `onto:propertyKey` 等），暂不保证支持所有 RDF Turtle 语法、OWL 推理或枚举完整约束。用户提供的 TTL 中 `onto:dataType "enum"` 只标明枚举型，若本体没有给出允许值列表，程序不能凭空判断哪一个枚举值合法。

单条断言的结构化属性保存在抽取缓存及详细 JSON 的 `entities[].assertions[].properties` 中。图数据库中实体节点的聚合描述仍沿用 LightRAG 方式；**若需要做强事务属性存储或面向 onto 的精细增量融合，应使用完整导出中的逐断言和证据进行治理，不应直接把聚合后的顶层属性当作已人工审核的事实**。
