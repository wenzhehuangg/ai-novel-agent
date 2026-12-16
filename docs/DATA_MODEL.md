# 数据模型与编辑不变量

状态：设计草案，**尚未创建业务数据库或执行迁移**。UUID 是引用身份；章号、标题、树位置都是可变显示属性。所有对象/关系属于一个 project，API 和数据库均拒绝跨项目引用。

## 概念表

| 表 | 关键字段 / 用途 | 阶段 |
|---|---|---|
| projects | id、title、目标、schema_version、metadata | MVP |
| entities | id、project_id、kind、head_revision_id、deleted_at；kind 为 idea/world/character/style/outline/manuscript/state 等 | MVP |
| revisions | id、entity_id、revision_no、title、body_markdown、attributes_json、canon_status、created_at、actor、operation_id、source_run_id；不可变完整快照 | MVP |
| outline_nodes | entity_id、parent_id、node_kind、sort_order；tree_revision；节点内容在 revisions，结构变更同步保存组级结构快照 | MVP |
| manuscripts | entity_id、chapter_id、scene_id 可空、editorial_status、based_on_outline_revision_id；与大纲独立版本 | MVP |
| relations | id、project_id、source_id、target_id、relation_type、attributes；关系历史随操作快照保存 | MVP |
| proposals / proposal_items | id、run_id、status、base_revision_map、scope、op_type、payload、dependencies、author_edited_payload、decision；拒绝记录保留 | MVP |
| operations | id、project_id、group_id、actor、kind、before_refs、after_refs、structure_snapshot、inverse_payload、idempotency_key UNIQUE | MVP |
| source_refs / task_inputs | 来源 entity/revision、chunk/文本范围、run；区分引用证据与硬依赖 | MVP |
| review_flags | subject、upstream_revision、reason、status、detected_by；待复核提示独立于内容状态 | MVP |
| prompts / prompt_versions | task_kind、模板文本、输入/输出 schema 版本、默认版本引用 | MVP |
| provider_profiles | endpoint、model、capabilities、credential_ref；无 Key 正文 | MVP |
| task_runs / attempts / run_events | 状态、输入快照、取消标志、输出草稿、usage、失败原因、事件序号 | MVP |
| state_entries | 角色/实体、字段、值、effective_chapter_id、来源定稿 revision、确认 operation；基础状态历史 | MVP |
| events / state_deltas | 参与者、地点、故事时间、因果、before/after、来源正文 revision；状态可按有效事件重建 | Phase 2 |
| knowledge_facts / visibility_grants | 事实、作者/读者/角色可知范围、获知事件、有效时间 | Phase 2；MVP 预留属性但不承诺模拟 |
| foreshadowing | setup/payoff chapter IDs、预期与实际回收、可知范围、status | Phase 2；MVP 可用手动资料条目 |
| retrieval_chunks / index_jobs | 来源 revision、hash、范围、index_generation、embedding_model、失效状态 | MVP 基础索引，Phase 2 扩展 |

查询热点字段用显式列；弹性人物属性/设定属性用 JSON，保存前按 kind schema 校验，不能整个应用塞一个不可约束的 JSON blob。关系、来源和提案目标必须可查询。UUID 唯一之外，revision 有 UNIQUE(entity_id, revision_no)，组合外键/服务验证保证同项目。entity head 指向同实体快照，所有更新在事务中完成。

## 状态分离

- 资料正式度：Draft / Provisional / Canon / Deprecated；默认正文只读当前有效 Canon。作者手动改正式内容可显式“保存并保持正式”或“另存草稿”，两种按钮可见。
- 正文编辑状态：draft / finalized，独立于资料正式度。定稿被作者编辑后形成新 draft，保留原定稿版本；不会直接替换旧定稿事实。
- 待复核：review_flags，不把一条 Canon 无意降级，也不自动重写正文。
- 删除：tombstone，立即排除检索；历史可恢复。MVP 不做不可逆清库。
- 状态提取：确认后才生效，唯一来源正文 revision + 提案 item 幂等键防重复。重定稿导致旧来源失效时，标记对应状态需复核，不悄悄继续使用失效状态；确认更正后更新当前快照。

## 变更协议示例

```json
{
  "proposal_id": "uuid",
  "scope": {"project_id": "uuid", "entity_ids": ["chapter-uuid"]},
  "base_revisions": {"chapter-uuid": 7},
  "items": [{
    "id": "item-uuid",
    "op": "replace_text_range",
    "target_id": "chapter-uuid",
    "base_revision": 7,
    "range": {"start_codepoint": 120, "end_codepoint": 180},
    "expected_text_hash": "sha256",
    "replacement": "作者可以先手动修改这里的候选文字。",
    "depends_on": []
  }]
}
```

边界统一 LF，存储不静默 Unicode 规范化。API 范围采用 Unicode code point；JS 编辑器 UTF-16 偏移通过明确转换适配，验中文、emoji、组合字符与 CRLF 导入。除版本一致，还检查选区原文 hash；不得依靠“相似段落”匹配替换。格式不同的全篇替换与选区替换是不同命令。

允许的提案 op 是类型化白名单，如 create_entity/update_fields/replace_text_range/move_node/split_node/merge_nodes/deprecate_entity/create_state_entry；AI 不能提供 SQL 或文件路径。应用时校验类型、范围、project、revision、受影响对象和依赖闭包。接受可编辑候选会形成新候选版本，保留模型原输出。

## 树形编辑与正文关联

- 树允许 book/volume/arc/chapter/scene，卷/弧可省略；可直接在 book 下建章。不强迫所有层级填满，不允许循环或跨项目父子。移动前后正文 chapter_id 不变，章号按阅读顺序派生。
- 同级 sort_order 用整数间隔排序；必要时同事务重编号。项目 tree_revision 防止两个窗口同时拖拽覆盖。百万字内容不参与树排序请求。
- 删除容器提供“保留并上移子节点”或“子树进入回收站”；有关正文时明确列出关联处理，默认不级联物理删除。删除章可将正文移入未归属区，历史引用仍保留。
- 拆章：作者选中正文切分点、新标题与目标位置，事务创建新章/新正文、保存来源关系；原 ID 保留给选定的一部分。仅拆大纲不能自动切正文。
- 合章：作者指定保留 ID、正文合并顺序和分隔；其他 ID tombstone 并保存 merged_into 映射与历史，引用可追溯。拆分/合并人物或世界条目也用显式字段和关系分配预览，不靠名称猜测。
- 合并/拆分大纲、设定或人物可能影响引用与状态；UI 列出重新指向项和待复核项，作者提交后原子应用。MVP 可以用对话框完成，不要求复杂画布。
- 简单名称变化不做全书字符串替换；保留别名和 ID 引用，正文改名作为另一个可选提案。

## 影响与时间范围

MVP 追踪生成输入依赖和显式关系；上游修订变更标记直接/传递依赖。对人工正文未标注的隐式事实只给可能影响/待检查提示，不能宣称发现全部逻辑冲突。Phase 2 增加实体抽取与证据位置，AI 扩展影响仍需作者审核。

状态不能直接取“全库最后一次修改”。MVP 按目标章节主线顺序读取此前确认状态；移动章节会使相关状态与摘要待复核。Phase 2 显式区分叙述顺序与故事时间，支持回忆/插叙的有效区间和时间线。不能把树排序值当作永久剧情时间。

## 导出与恢复

阅读导出：按树顺序 TXT/Markdown；可编辑交换：带稳定 ID/revision 的 Markdown + 项目 JSON；完整备份：SQLite 一致快照 + 附件 + manifest(schema_version、app_version、hash)。单纯 Markdown 不宣称可恢复全部历史。

MVP 恢复完整备份到新目录，验证 hash、外键、head 修订和正文引用；同项目交换导入按 ID/revision 检测冲突，默认新项目导入，禁止静默覆盖。完整备份保留历史/关系/Prompt/提案，不包含 Key、endpoint 凭据或绝对个人路径。索引可重建。
