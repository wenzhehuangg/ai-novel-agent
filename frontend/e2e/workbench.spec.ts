import { test, expect, type Page } from "@playwright/test";

test("debug panel records a browser error and displays it without reloading", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByTitle("项目设置与备份", { exact: true }).click();
  await page.getByRole("button", { name: "调试模式与错误记录" }).click();
  const dialog = page.getByRole("dialog", { name: "调试模式" });
  const toggle = dialog.getByRole("checkbox", { name: "记录前端与后端报错" });
  if (!(await toggle.isChecked())) await toggle.click();
  await expect(toggle).toBeChecked();
  await expect(toggle).toBeEnabled();
  const message = `test browser exception ${Date.now()}`;
  await page.evaluate((message) => {
    window.dispatchEvent(
      new ErrorEvent("error", { message, error: new Error(message) }),
    );
  }, message);
  await expect(dialog.getByRole("list", { name: "错误记录" })).toContainText(
    message,
  );
  await toggle.click();
  await expect(toggle).not.toBeChecked();
  await expect(toggle).toBeEnabled();
});

test("new projects enter the guide, advance in order, and allow manual navigation", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "六步引导验收 · " + Date.now());
  const guide = page.getByRole("region", { name: "小说创作引导" });
  const step = (name: string) =>
    expect(guide.getByRole("heading", { name, exact: true })).toBeVisible();
  await step("想法灵感");
  await guide.getByRole("button", { name: "新建创意", exact: true }).click();
  await page.getByLabel("新建标题").fill("来自雨夜的灵感");
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await page
    .getByRole("textbox", { name: "正文编辑器" })
    .fill("一封匿名信改变了继承人的决定。");
  await guide.getByRole("button", { name: "保存并继续" }).click();
  await step("世界观和人物");
  await expect(guide.getByRole("button", { name: "新建人物" })).toBeVisible();
  await guide.getByRole("button", { name: "跳过此步" }).click();
  await step("初步大纲约束");
  await guide.getByRole("button", { name: "新建大纲约束" }).click();
  await expect(page.getByLabel("新建标题")).toHaveValue("大纲约束");
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await page
    .getByRole("textbox", { name: "正文编辑器" })
    .fill("故事只在七天内发生。");
  await guide.getByRole("button", { name: "保存并继续" }).click();
  await step("大纲");
  await page.reload();
  await step("大纲");
  await guide.getByRole("button", { name: "跳过此步" }).click();
  await step("细纲");
  await expect(guide.getByRole("button", { name: "新建章节" })).toBeVisible();
  await guide.getByRole("button", { name: "跳过此步" }).click();
  await step("正文");
  await page.getByRole("button", { name: /创意与目标/ }).click();
  await expect(guide).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "一封匿名信",
  );
  await page.getByRole("button", { name: "创作引导", exact: true }).click();
  await step("正文");
  await guide.getByRole("button", { name: "完成引导" }).click();
  await expect(guide).toHaveCount(0);
});

test("one concept produces one review at a time through the final chapter", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "自动创作验收 · " + Date.now());
  const writing = page.getByRole("region", { name: "AI 自动创作" });
  const guide = page.getByRole("region", { name: "小说创作引导" });
  const confirm = writing.getByRole("button", {
    name: "确认并继续",
    exact: true,
  });
  const generate = writing.getByRole("button", {
    name: "开始生成",
    exact: true,
  });
  const checkVolumeCards = writing.getByRole("button", {
    name: "开始核对制卡",
  });
  const confirmCards = writing.getByRole("button", {
    name: "确认制卡并进入细纲",
  });
  await writing.getByLabel("你的小说概念").fill("钟倒转时，雨水就倒流。");
  await writing.getByLabel("生成模型").selectOption("mock");
  await writing.getByRole("button", { name: "开始创作" }).click();
  await expect(confirm).toHaveCount(1);
  await expect(page.getByText("创作助手", { exact: true })).toHaveCount(0);
  await writing.getByText("编辑草案", { exact: true }).click();
  await writing.getByLabel("核心看点").fill("作者补充：只有主角记得上一分钟。");
  await page.getByRole("button", { name: "人物", exact: true }).click();
  await expect(writing).toHaveCount(0);
  await page.getByRole("button", { name: "创作引导", exact: true }).click();
  await writing.getByText("编辑草案", { exact: true }).click();
  await expect(writing.getByLabel("核心看点")).toHaveValue(
    "作者补充：只有主角记得上一分钟。",
  );
  await confirm.click();
  await expect(
    writing.getByRole("heading", { name: "世界观和人物" }),
  ).toBeVisible();
  await expect(writing.getByLabel("草案标题")).toHaveCount(0);
  await expect(writing.getByLabel("生成修改建议")).toBeVisible();
  await page.getByRole("button", { name: /创意与目标/ }).click();
  await expect(page.getByLabel("核心看点")).toHaveValue(
    "作者补充：只有主角记得上一分钟。",
  );
  await page.getByLabel("核心看点").fill("作者定稿：主角能记得上一分钟。");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.locator(".save-status")).toContainText("已保存");
  await expect(page.getByText("创作助手", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "创作引导", exact: true }).click();
  for (const name of [
    "世界观和人物",
    "初步大纲约束",
    "大纲",
    "本卷设定与人物审核",
    "细纲",
    "第 1 章",
    "第 2 章",
    "细纲",
    "第 3 章",
  ]) {
    await expect(
      writing.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
    if (name === "世界观和人物")
      await writing.getByLabel("生成修改建议").fill("让主要势力彼此有制衡。");
    if (name === "第 1 章")
      await writing.getByLabel("本章目标字数").fill("1800");
    await (name === "本卷设定与人物审核" ? checkVolumeCards : generate).click();
    if (name === "世界观和人物") {
      const list = writing.getByRole("list", { name: "待审条目" });
      await expect(list.getByRole("button")).toHaveCount(4);
      await expect(
        writing.getByRole("region", { name: "制卡核对清单" }),
      ).toContainText("巡夜队");
      await expect(writing.getByLabel("草案标题")).toHaveCount(0);
      await list.getByRole("button", { name: /人物 主角/ }).click();
      const detail = page.getByRole("dialog");
      await detail.getByText("编辑草案", { exact: true }).click();
      await detail
        .getByRole("textbox", { name: "动机", exact: true })
        .fill("作者设定的动机");
      await detail.getByRole("button", { name: "返回列表" }).click();
      await list.getByRole("button", { name: /人物 主角/ }).click();
      await detail.getByText("编辑草案", { exact: true }).click();
      await expect(
        detail.getByRole("textbox", { name: "动机", exact: true }),
      ).toHaveValue("作者设定的动机");
      await detail.getByRole("button", { name: "返回列表" }).click();
    }
    if (name === "大纲") {
      const list = writing.getByRole("list", { name: "待审条目" });
      await expect(list.getByRole("button")).toHaveCount(4);
      await list.getByRole("button", { name: /卷纲 当前卷/ }).click();
      await page
        .getByRole("dialog")
        .getByText("编辑草案", { exact: true })
        .click();
      await expect(
        page
          .getByRole("dialog")
          .getByRole("textbox", { name: "本卷目标", exact: true }),
      ).toBeVisible();
      await page
        .getByRole("dialog")
        .getByRole("button", { name: "返回列表" })
        .click();
    }
    if (name === "第 1 章") {
      await writing.getByText("编辑草案", { exact: true }).click();
      await expect(writing.getByLabel("全章正文")).toBeVisible();
      await expect(
        writing.getByRole("button", { name: /收束当前段|提前结束故事弧/ }),
      ).toHaveCount(0);
    }
    if (name === "本卷设定与人物审核") {
      await expect(
        writing.getByRole("region", { name: "制卡核对清单" }),
      ).toBeVisible();
      await expect(generate).toHaveCount(0);
      const states = writing.getByRole("region", { name: "故事弧状态变更" });
      await expect(
        states.getByText("开篇故事弧", { exact: true }),
      ).toBeVisible();
      await states.getByText("编辑守夜人状态", { exact: true }).click();
      await states
        .getByRole("textbox", { name: "守夜人", exact: true })
        .fill("守夜人公开加入调查。");
    }
    const approval =
      name === "细纲"
        ? writing.getByRole("button", { name: "确认并进入正文", exact: true })
        : name === "本卷设定与人物审核"
          ? confirmCards
          : confirm;
    await expect(approval).toHaveCount(1);
    await expect(
      guide.getByRole("button", { name: "下一步", exact: true }),
    ).toHaveCount(0);
    if (name === "第 1 章") {
      await writing.getByRole("button", { name: "确认并预拟下一卷" }).click();
      const previewHeading = writing.getByRole("heading", {
        name: "预拟下一卷大纲",
      });
      await expect(previewHeading).toBeVisible();
      await expect(
        writing.getByRole("heading", { name: "第 1 章", exact: true }),
      ).toHaveCount(0);
      await writing.getByRole("button", { name: "生成下一卷参考大纲" }).click();
      await expect(
        writing.getByRole("list", { name: "待审条目" }).getByRole("button"),
      ).toHaveCount(3);
      await expect(previewHeading).toBeVisible();
      await writing.getByRole("button", { name: "保存为大纲参考" }).click();
      await expect(
        writing.getByRole("heading", { name: "第 2 章", exact: true }),
      ).toBeVisible();
    } else {
      await approval.click();
    }
  }
  await expect(
    writing.getByRole("heading", { name: "这一卷写完了" }),
  ).toBeVisible();
  await writing.getByRole("button", { name: "生成下一卷大纲" }).click();
  await expect(
    writing.getByRole("list", { name: "待审条目" }).getByRole("button"),
  ).toHaveCount(3);
  await confirm.click();
  await checkVolumeCards.click();
  await confirmCards.click();
  for (const name of ["细纲", "第 4 章", "第 5 章", "细纲", "第 6 章"]) {
    await expect(
      writing.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
    await generate.click();
    await (
      name === "细纲"
        ? writing.getByRole("button", { name: "确认并进入正文" })
        : confirm
    ).click();
  }
  await expect(
    writing.getByRole("heading", { name: "这一卷写完了" }),
  ).toBeVisible();
  await writing.getByRole("button", { name: "全书完结", exact: true }).click();
  await expect(
    page.getByText("全书正文已完成审核", { exact: true }),
  ).toBeVisible();
});

test("the task follows the selected entry and a discussion can become an editable proposal", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "单条协作验收 · " + Date.now());
  await newEntity(page, "volume", "雾港大纲");
  const task = page.getByLabel("创作任务");
  await expect(task).toHaveValue("outline");
  await newEntity(page, "character", "港口看守人");
  await expect(task).toHaveValue("character");
  await page.getByRole("button", { name: "使用条目模块" }).click();
  await page.getByLabel("身份", { exact: true }).fill("巡逻员");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.locator(".save-status")).toContainText("已保存");
  await page.getByRole("button", { name: "先讨论方案", exact: true }).click();
  const discussion = page.getByRole("dialog", { name: "讨论条目修改" });
  const input = discussion.getByRole("textbox", { name: "讨论或补充要求" });
  await input.fill("这个人物为什么先隐藏身份？");
  await discussion.getByRole("button", { name: "发送", exact: true }).click();
  const log = discussion.getByRole("log", { name: "讨论记录" });
  await expect(log.locator("li")).toHaveCount(2);
  await input.fill("让他在**下一幕承认**自己是巡逻员。");
  await discussion.getByRole("button", { name: "发送", exact: true }).click();
  await expect(log.locator("li")).toHaveCount(4);
  await expect(
    log.locator("li[data-role='assistant'] .markdown-output strong"),
  ).toHaveText("下一幕承认");
  await discussion.getByRole("button", { name: "按讨论生成修改提案" }).click();
  await expect(
    discussion.getByRole("region", { name: "单条修改提案" }),
  ).toContainText("下一幕承认");
  await discussion.getByRole("button", { name: "载入编辑器" }).click();
  await expect(
    page.getByRole("textbox", { name: "身份", exact: true }),
  ).toHaveValue(/下一幕承认/);
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeEnabled();
});

test("the draft window can rewrite just one entry of the pending batch", async ({
  page,
}) => {
  await page.goto("/");
  const title = "局部重写验收 · " + Date.now();
  await newProject(page, title);
  const project = page.getByLabel("当前项目");
  await expect(project.locator("option:checked")).toHaveText(title);
  const id = await project.inputValue();
  const { token } = await (await page.request.get("/api/session")).json();
  const started = await page.request.post(
    `/api/projects/${id}/workflow/start`,
    {
      headers: { "X-Workbench-Token": token },
      data: { stage: 3, concept: "追查一封信。", provider: "mock" },
    },
  );
  expect(started.ok()).toBeTruthy();
  await page.reload();
  const writing = page.getByRole("region", { name: "AI 自动创作" });
  const list = writing.getByRole("list", { name: "待审条目" });
  await list.getByRole("button", { name: /故事弧 开篇故事弧/ }).click();
  const draft = page.getByRole("dialog", { name: "开篇故事弧" });
  await draft.getByRole("button", { name: "只重写这一条" }).click();
  await draft
    .getByRole("textbox", { name: "这条要怎么改" })
    .fill("追查者要承担代价。");
  await draft.getByRole("button", { name: "生成单条修改提案" }).click();
  await draft.getByRole("button", { name: "应用到待审草案" }).click();
  await draft.getByText("编辑草案", { exact: true }).click();
  await expect(
    draft.getByRole("textbox", { name: "本段冲突", exact: true }),
  ).toHaveValue(/追查者要承担代价/);
  await draft.getByRole("button", { name: "下一条" }).click();
  await page
    .getByRole("dialog", { name: "本卷收束故事弧" })
    .getByText("编辑草案", { exact: true })
    .click();
  await expect(
    page
      .getByRole("dialog", { name: "本卷收束故事弧" })
      .getByRole("textbox", { name: "本段冲突", exact: true }),
  ).toHaveValue("主角必须公开线索或独自承担风险。");
});

test("a single structured candidate previews Markdown and saves the edited module", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "模块提案验收 · " + Date.now());
  await newEntity(page, "character", "雾港守卫");
  await page.getByRole("button", { name: "使用条目模块" }).click();
  await page.getByRole("textbox", { name: "身份", exact: true }).fill("旧身份");
  await page
    .getByRole("textbox", { name: "动机", exact: true })
    .fill("守护港口");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.locator(".save-status")).toContainText("已保存");
  await page.getByLabel("创作要求").fill("成为**巡逻队长**。");
  await page.getByRole("button", { name: "生成候选", exact: true }).click();
  const preview = page.getByRole("region", { name: "提案预览" });
  await expect(preview.locator("strong")).toHaveText("巡逻队长");
  await expect(preview).toContainText("旧身份");
  await expect(preview).toContainText("守护港口");
  await page.getByText("编辑提案", { exact: true }).click();
  await expect(page.getByLabel("提案补充内容")).toHaveValue("");
  await page
    .getByRole("complementary")
    .getByRole("textbox", { name: "身份", exact: true })
    .fill("船队队长");
  await page.getByRole("button", { name: "接受提案", exact: true }).click();
  await expect(
    page.getByRole("main").getByRole("textbox", { name: "身份", exact: true }),
  ).toHaveValue("船队队长");
  await expect(
    page.getByRole("main").getByLabel("补充内容", { exact: true }),
  ).toHaveCount(0);
});

test("entry discussion expands to a selectable collaboration plan and only saves the selected entry", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "联动验收 · " + Date.now());
  await newEntity(page, "world", "旧港规则");
  await body(page, "夜里不能出城。");
  await newEntity(page, "character", "雾港看守");
  await body(page, "他在雾港看门。");
  await page.getByRole("button", { name: "先讨论方案", exact: true }).click();
  const single = page.getByRole("dialog", { name: "讨论条目修改" });
  await single
    .getByRole("textbox", { name: "讨论或补充要求" })
    .fill("他这次出门有点突然。");
  await single.getByRole("button", { name: "发送", exact: true }).click();
  await expect(single.getByRole("log").locator("li")).toHaveCount(2);
  await single.getByRole("button", { name: "扩展为联动修改" }).click();
  const dialog = page.getByRole("dialog", { name: "AI 联动修改" });
  await expect(dialog.getByRole("log")).toContainText("他这次出门有点突然。");
  await dialog.getByRole("button", { name: "生成联动提案" }).click();
  await dialog.getByRole("button", { name: "查看提案" }).click();
  const list = dialog.getByRole("list", { name: "联动提案条目" });
  await expect(list.getByRole("checkbox")).toHaveCount(2);
  await list.getByRole("checkbox", { name: "应用 旧港规则" }).uncheck();
  await list
    .getByRole("listitem")
    .filter({ hasText: "雾港看守" })
    .getByRole("button", { name: "查看差异" })
    .click();
  await expect(dialog.getByText("正文差异", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "返回提案" }).click();
  await dialog.getByRole("button", { name: "应用所选修改（1）" }).click();
  await expect(
    dialog.getByRole("heading", { name: "修改已保存到项目 · 1 个条目" }),
  ).toBeVisible();
  await dialog.getByRole("button", { name: "关闭联动修改" }).click();
  await page.getByRole("button", { name: /一致性检查/ }).click();
  const checks = page.getByRole("dialog", { name: "一致性检查" });
  await expect(
    checks.getByText("当前使用本地规则", { exact: false }),
  ).toBeVisible();
  await checks.getByRole("button", { name: "检查所选范围" }).click();
  await expect(checks.getByRole("status")).toContainText(/待查|上次检查/);
  await checks.getByRole("button", { name: "关闭一致性检查" }).click();
  const projects = await page.getByLabel("当前项目").inputValue();
  const state = await page.request.get(
    "/api/projects/" + projects + "/entities",
  );
  const rows = (await state.json()).entities as {
    title: string;
    body: string;
    revision: number;
  }[];
  expect(rows.find((row) => row.title === "旧港规则")?.body).toBe(
    "夜里不能出城。",
  );
  expect(rows.find((row) => row.title === "雾港看守")?.body).toContain(
    "模拟联动修改",
  );
});

test("a ten-chapter outline review offers writing or another outline round", async ({
  page,
}) => {
  await page.goto("/");
  const title = "细纲分轮验收 · " + Date.now();
  await newProject(page, title);
  const project = page.getByLabel("当前项目");
  await expect(project.locator("option:checked")).toHaveText(title);
  const id = await project.inputValue();
  const session = await (await page.request.get("/api/session")).json();
  const headers = { "X-Workbench-Token": session.token };
  const outline = await page.request.post(`/api/projects/${id}/entities`, {
    headers,
    data: {
      kind: "arc",
      title: "十二章大纲",
      status: "Canon",
      attributes: { planned_chapters: 12 },
    },
  });
  expect(outline.ok()).toBeTruthy();
  const start = await page.request.post(`/api/projects/${id}/workflow/start`, {
    headers,
    data: { stage: 4, concept: "从雨夜开始的旅程。", provider: "mock" },
  });
  expect(start.ok()).toBeTruthy();
  await page.reload();
  const writing = page.getByRole("region", { name: "AI 自动创作" });
  const write = writing.getByRole("button", {
    name: "确认并进入正文",
    exact: true,
  });
  const continueOutline = writing.getByRole("button", {
    name: "确认并继续细纲",
    exact: true,
  });
  await expect(
    writing.getByText("本轮已生成 10 / 10 章", { exact: false }),
  ).toBeVisible();
  await expect(write).toBeVisible();
  await continueOutline.click();
  await writing.getByLabel("本轮生成章数").fill("2");
  await writing.getByRole("button", { name: "开始生成", exact: true }).click();
  await expect(
    writing.getByText("本轮已生成 2 / 2 章", { exact: false }),
  ).toBeVisible();
  await expect(
    writing.getByRole("button", { name: /章节细纲 第 11 章/ }),
  ).toBeVisible();
  await expect(continueOutline).toHaveCount(0);
  await write.click();
  await writing.getByRole("button", { name: "开始生成", exact: true }).click();
  await expect(
    writing.getByRole("heading", { name: "第 1 章", exact: true }),
  ).toBeVisible();
  await writing
    .getByRole("button", { name: "确认本章并切换到分段大纲" })
    .click();
  await expect(
    writing.getByRole("heading", { name: "第 2 章", exact: true }),
  ).toBeVisible();
  await expect(
    writing.getByText("当前故事弧 · 十二章大纲", { exact: true }),
  ).toBeVisible();
  await expect(
    writing.getByRole("button", { name: "开始生成", exact: true }),
  ).toBeVisible();
});

test("fine outlines and a reference volume can be planned without generating prose", async ({
  page,
}) => {
  await page.goto("/");
  const title = "提前规划验收 · " + Date.now();
  await newProject(page, title);
  const project = page.getByLabel("当前项目");
  await expect(project.locator("option:checked")).toHaveText(title);
  const id = await project.inputValue();
  const { token } = await (await page.request.get("/api/session")).json();
  const headers = { "X-Workbench-Token": token };
  const start = await page.request.post(`/api/projects/${id}/workflow/start`, {
    headers,
    data: {
      stage: 3,
      concept: "从钟楼出发。",
      provider: "mock",
      confirm_before_generation: true,
    },
  });
  expect(start.ok()).toBeTruthy();
  await page.reload();
  const writing = page.getByRole("region", { name: "AI 自动创作" });
  const generate = writing.getByRole("button", {
    name: "开始生成",
    exact: true,
  });
  const toProse = writing.getByRole("button", { name: "确认并进入正文" });
  const planFine = writing.getByRole("button", {
    name: "继续生成细纲",
    exact: true,
  });
  await writing
    .getByRole("button", { name: "确认并继续", exact: true })
    .click();
  await writing.getByRole("button", { name: "开始核对制卡" }).click();
  await writing.getByRole("button", { name: "确认制卡并进入细纲" }).click();
  await generate.click();
  await toProse.click();
  await planFine.click();
  await expect(
    writing.getByText("细纲规划 · 本卷收束故事弧", { exact: true }),
  ).toBeVisible();
  const backToVolume = writing.getByRole("button", {
    name: "回卷纲",
    exact: true,
  });
  const fineCount = writing.getByLabel("本轮生成章数");
  const feedback = writing.getByLabel("生成修改建议");
  await fineCount.fill("2");
  await feedback.fill("细纲保留来信的伏笔。");
  await backToVolume.click();
  await expect(
    writing.getByRole("heading", { name: "预拟下一卷大纲" }),
  ).toBeVisible();
  await expect(feedback).toHaveValue("");
  await writing.getByRole("button", { name: "返回细纲设置" }).click();
  await expect(fineCount).toHaveValue("2");
  await expect(feedback).toHaveValue("细纲保留来信的伏笔。");
  await backToVolume.click();
  await writing.getByRole("button", { name: "生成下一卷参考大纲" }).click();
  await writing.getByRole("button", { name: "保存为大纲参考" }).click();
  await expect(
    writing.getByText("细纲规划 · 本卷收束故事弧", { exact: true }),
  ).toBeVisible();
  await expect(fineCount).toHaveValue("2");
  await expect(feedback).toHaveValue("细纲保留来信的伏笔。");
  await writing.getByRole("button", { name: "返回正文设置" }).click();
  await expect(
    writing.getByRole("heading", { name: "第 1 章", exact: true }),
  ).toBeVisible();
  await planFine.click();
  await generate.click();
  await expect(writing.getByLabel("草案标题")).toHaveValue("第 3 章");
  await toProse.click();
  await expect(planFine).toHaveCount(0);
  await writing
    .getByRole("button", { name: "预拟下一卷", exact: true })
    .click();
  await writing.getByRole("button", { name: "生成下一卷参考大纲" }).click();
  await writing.getByRole("button", { name: "保存为大纲参考" }).click();
  await expect(
    writing.getByRole("heading", { name: "第 1 章", exact: true }),
  ).toBeVisible();
  const { entities } = await (
    await page.request.get(`/api/projects/${id}/entities`, { headers })
  ).json();
  expect(
    entities.filter((row: { kind: string }) => row.kind === "manuscript"),
  ).toHaveLength(0);
  expect(
    entities.some(
      (row: { kind: string; status: string }) =>
        row.kind === "volume" && row.status === "Draft",
    ),
  ).toBeTruthy();
});

test("deleting the active volume takes the guide from fine outline back to outline", async ({
  page,
}) => {
  await page.goto("/");
  const title = "大纲缺失回退验收 · " + Date.now();
  await newProject(page, title);
  const project = page.getByLabel("当前项目");
  await expect(project.locator("option:checked")).toHaveText(title);
  const id = await project.inputValue();
  const session = await (await page.request.get("/api/session")).json();
  const start = await page.request.post(`/api/projects/${id}/workflow/start`, {
    headers: { "X-Workbench-Token": session.token },
    data: {
      stage: 3,
      concept: "在钟楼追查一封信。",
      confirm_before_generation: true,
    },
  });
  expect(start.ok()).toBeTruthy();
  await page.reload();
  const writing = page.getByRole("region", { name: "AI 自动创作" });
  await writing
    .getByRole("button", { name: "确认并继续", exact: true })
    .click();
  await writing.getByRole("button", { name: "开始核对制卡" }).click();
  await writing.getByRole("button", { name: "确认制卡并进入细纲" }).click();
  await expect(
    writing.getByRole("heading", { name: "细纲", exact: true }),
  ).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "移入回收站 当前卷" }).click();
  await expect(
    writing.getByRole("heading", { name: "大纲", exact: true }),
  ).toBeVisible();
  await expect(writing.getByText(/当前上层大纲已缺失/)).toBeVisible();
  await expect(
    writing.getByRole("button", { name: "开始生成", exact: true }),
  ).toBeVisible();
});

test("sidebar deletion and permanent trash deletion preserve another entry's draft", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "条目回收站验收 · " + Date.now());
  await newEntity(page, "world", "准备删除的设定");
  await newEntity(page, "world", "继续编辑的设定");
  const editor = page.getByRole("textbox", { name: "正文编辑器" });
  await editor.fill("保留这份未保存草稿。");
  await expect(
    page.getByRole("button", { name: "移入回收站", exact: true }),
  ).toHaveCount(0);
  const deleteFromSidebar = page.getByRole("button", {
    name: "移入回收站 准备删除的设定",
    exact: true,
  });
  const softConfirm = page.waitForEvent("dialog").then(async (dialog) => {
    expect(dialog.message()).toContain("将「准备删除的设定」移入回收站");
    await dialog.accept();
  });
  await deleteFromSidebar.click();
  await softConfirm;
  await expect(deleteFromSidebar).toHaveCount(0);
  await expect(editor).toContainText("保留这份未保存草稿");

  await page.getByRole("button", { name: "回收站", exact: true }).click();
  const purge = page.getByRole("button", {
    name: "彻底删除 准备删除的设定",
    exact: true,
  });
  await expect(purge).toBeVisible();
  page.once("dialog", (dialog) => dialog.dismiss());
  await purge.click();
  await expect(purge).toBeVisible();
  const permanentConfirm = page.waitForEvent("dialog").then(async (dialog) => {
    expect(dialog.message()).toContain("无法撤销");
    await dialog.accept();
  });
  await purge.click();
  await permanentConfirm;
  await expect(purge).toHaveCount(0);
  await expect(page.getByLabel("条目标题")).toHaveValue("继续编辑的设定");
  await expect(editor).toContainText("保留这份未保存草稿");
});

test("API can be saved and reset in settings without reading the key back", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "模型来源验收 · " + Date.now());
  await newEntity(page, "character", "看守人");
  await page.getByTitle("项目设置与备份", { exact: true }).click();
  const key = page.getByLabel("API Key", { exact: true });
  await page.getByLabel("API 基础地址").fill("https://models.example/v1");
  await page.getByLabel("默认模型名").fill("example-model");
  await key.fill("example-browser-test-credential");
  await page.getByRole("button", { name: "保存 API 配置" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "API 配置已保存" }),
  ).toBeVisible();
  await expect(key).toHaveValue("");
  await page.route("/api/session", (route) => route.fulfill({ status: 503 }), {
    times: 1,
  });
  await page.reload();
  await expect(page.getByLabel("模型来源")).toHaveValue("compatible");
  await page.getByTitle("项目设置与备份", { exact: true }).click();
  await expect(page.getByLabel("默认模型名")).toHaveValue("example-model");
  await expect(page.getByRole("button", { name: "测试连接" })).toBeEnabled();
  await expect(key).toHaveValue("");
  await page.getByRole("button", { name: "清除本机配置" }).click();
  await expect(page.getByRole("button", { name: "清除本机配置" })).toHaveCount(
    0,
  );
});

async function newProject(page: Page, name: string) {
  await page.getByTitle("新建项目", { exact: true }).click();
  await page.getByLabel("新建标题").fill(name);
  await page.getByRole("button", { name: "确认创建", exact: true }).click();
  await expect(page.getByLabel("当前项目")).toHaveValue(/.+/);
}
async function newEntity(
  page: Page,
  kind: string,
  title: string,
  parent?: string,
) {
  await page.getByTitle("新建条目", { exact: true }).click();
  await page.getByLabel("新建标题").fill(title);
  await page.getByLabel("新建类型").selectOption(kind);
  if (parent)
    await page.getByLabel("放在条目下").selectOption({ label: parent });
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await expect(page.getByLabel("条目标题")).toHaveValue(title);
}
async function body(page: Page, text: string) {
  const editor = page.getByRole("textbox", { name: "正文编辑器" });
  await editor.fill(text);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.locator(".save-status")).toContainText("已保存");
}

test("project folder manager opens, deletes and restores a novel with its revisions", async ({
  page,
}) => {
  await page.goto("/");
  const title = "项目文件夹验收 · " + Date.now();
  await newProject(page, title);
  await newEntity(page, "world", "保留历史的设定");
  await body(page, "原来的世界观。");
  await body(page, "恢复后仍在的新版本。");
  const id = await page.getByLabel("当前项目").inputValue();
  await newProject(page, title + "（另一部）");
  await page.getByLabel("管理项目文件夹", { exact: true }).click();
  const manager = page.getByRole("dialog", { name: "管理项目文件夹" });
  await expect(
    manager.getByText("项目数据目录", { exact: true }),
  ).toBeVisible();
  await manager.getByLabel("搜索小说项目").fill(id);
  const row = manager.getByRole("listitem").filter({ hasText: title });
  await expect(row).toHaveCount(1);
  await expect(row.getByRole("button", { name: "浏览文件夹" })).toBeEnabled();
  await row.getByRole("button", { name: "打开项目", exact: true }).click();
  await expect(page.getByLabel("当前项目")).toHaveValue(id);
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "恢复后仍在的新版本",
  );

  await page.getByLabel("管理项目文件夹", { exact: true }).click();
  await manager.getByLabel("搜索小说项目").fill(id);
  await row.getByRole("button", { name: "删除项目", exact: true }).click();
  const confirm = manager.getByRole("group", { name: "确认删除小说项目" });
  await expect(confirm).toContainText(title);
  await confirm.getByRole("button", { name: "取消删除" }).click();
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "删除项目", exact: true }).click();
  await confirm.getByRole("button", { name: "移到项目回收站" }).click();
  await expect(page.getByLabel("当前项目")).toHaveValue("");
  await expect(row).toHaveCount(0);
  await manager
    .getByRole("button", { name: "项目回收站", exact: true })
    .click();
  await expect(row).toContainText(".project-trash");
  await row.getByRole("button", { name: "恢复项目", exact: true }).click();
  await expect(row).toHaveCount(0);
  await manager.getByRole("button", { name: "创作中", exact: true }).click();
  await row.getByRole("button", { name: "打开项目", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "恢复后仍在的新版本",
  );
  await page.getByRole("button", { name: "版本历史", exact: true }).click();
  await expect(page.locator(".history-list button")).toHaveCount(3);
});

test("manual writing persists, history restores, mock proposals are reviewed in the UI", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page.getByText("故事从你的选择开始")).toBeVisible();
  await newProject(page, "浏览器验收 · " + Date.now());
  await newEntity(page, "world", "云归宗");
  await body(page, "修炼必须付出代价。\n青云宗不允许凭空恢复灵力。");
  await page.getByLabel("资料状态").selectOption("Canon");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.locator(".save-status")).toContainText("已保存");
  await page.reload();
  await page.getByTitle("云归宗", { exact: true }).click();
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "修炼必须付出代价",
  );
  await expect(page.getByLabel("资料状态")).toHaveValue("Canon");
  await body(page, "作者亲自修改的新规则🙂");
  await page.getByRole("button", { name: "版本历史", exact: true }).click();
  await page.getByRole("button", { name: /r2 / }).click();
  await expect(page.locator(".diff-text")).toContainText("修炼必须付出代价");
  await page.getByRole("button", { name: "将此历史恢复为新版本" }).click();
  await page.getByRole("button", { name: "编辑", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "修炼必须付出代价",
  );
  await page.getByLabel("创作任务").selectOption("world");
  await page.getByLabel("创作要求").fill("补充宗门收徒规则");
  await page.getByRole("button", { name: "生成候选", exact: true }).click();
  await page.getByText("编辑提案", { exact: true }).click();
  await expect(page.getByLabel("候选内容")).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "正文编辑器" }),
  ).not.toContainText("补充宗门收徒规则");
  await page
    .getByLabel("候选内容")
    .fill("**作者最终接受的规则**：每次施法都需消耗灵力。");
  await expect(
    page.getByRole("region", { name: "提案预览" }).locator("strong"),
  ).toHaveText("作者最终接受的规则");
  await page.getByRole("button", { name: "接受提案", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "作者最终接受的规则",
  );
  await page.screenshot({
    path: "../.local/workbench-reviewed.png",
    fullPage: true,
  });
  expect(errors).toEqual([]);
});

test("outline to prose to reviewed state can be completed without an API key", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "闭环验收 · " + Date.now());
  await newEntity(page, "chapter", "第一章 风起");
  await body(
    page,
    "目标：进城寻找失散的友人。\n冲突：城门已封。\n结果：发现另一条路。",
  );
  await page.getByLabel("资料状态").selectOption("Canon");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.locator(".save-status")).toContainText("已保存");
  await page.getByLabel("创作任务").selectOption("write");
  await page.getByRole("button", { name: "预览实际上下文" }).click();
  await expect(page.getByText("实际发送消息")).toBeVisible();
  await page.getByRole("button", { name: "任务", exact: true }).click();
  await page.getByRole("button", { name: "生成候选", exact: true }).click();
  await page.getByText("编辑提案", { exact: true }).click();
  await expect(page.getByLabel("候选内容")).toBeVisible();
  await page
    .getByLabel("候选内容")
    .fill("城门已闭。林舟沿城墙向东走，在一口废井旁找到了友人留下的记号。");
  await page.getByRole("button", { name: "接受提案", exact: true }).click();
  await expect(page.locator(".kind-pill")).toHaveText("正文");
  await page.getByRole("button", { name: "确认定稿", exact: true }).click();
  await expect(page.getByText("已定稿", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "任务", exact: true }).click();
  await page.getByLabel("创作任务").selectOption("extract");
  await page.getByRole("button", { name: "生成候选", exact: true }).click();
  await page.getByText("编辑提案", { exact: true }).click();
  await expect(page.getByLabel("候选内容")).toBeVisible();
  await page
    .getByLabel("候选内容")
    .fill("林舟：城墙东侧，发现废井旁的记号；尚未找到友人。");
  await page.getByRole("button", { name: "接受提案", exact: true }).click();
  await expect(page.locator(".kind-pill")).toHaveText("状态");
  await page.screenshot({
    path: "../.local/workbench-state.png",
    fullPage: true,
  });
});

test("split, group undo, merge and backup restore are available in the UI", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "结构与备份验收 · " + Date.now());
  await newEntity(page, "world", "可拆分设定");
  await body(page, "第一条规则。第二条规则。");
  await page.getByRole("button", { name: "拆分", exact: true }).click();
  await page.getByLabel("新建标题").fill("拆分出的设定");
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await expect(page.getByTitle("拆分出的设定", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "操作记录", exact: true }).click();
  await page
    .locator(".operation-list>div")
    .first()
    .getByRole("button", { name: "撤销整组" })
    .click();
  await page.getByRole("button", { name: "关闭对话框" }).click();
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "第一条规则。第二条规则。",
  );
  await expect(page.getByTitle("拆分出的设定", { exact: true })).toHaveCount(0);
  await newEntity(page, "world", "合并来源");
  await body(page, "来源内容");
  await page.getByTitle("可拆分设定", { exact: true }).click();
  await page.getByRole("button", { name: "合并", exact: true }).click();
  await page.getByLabel("目标条目").selectOption({ label: "合并来源" });
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "来源内容",
  );
  await page.getByTitle("项目设置与备份", { exact: true }).click();
  const downloadPromise = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "完整备份 .zip", exact: true })
    .click();
  const download = await downloadPromise;
  const backupPath = await download.path();
  expect(backupPath).toBeTruthy();
  const originalId = await page.getByLabel("当前项目").inputValue();
  await page
    .locator('input[type=file][accept=".zip"]')
    .setInputFiles(backupPath!);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByLabel("当前项目")).not.toHaveValue(originalId);
  await page
    .getByRole("navigation", { name: "创作目录" })
    .getByRole("button", { name: /世界观/ })
    .click();
  await page.getByTitle("可拆分设定", { exact: true }).click();
  await expect(page.getByRole("textbox", { name: "正文编辑器" })).toContainText(
    "来源内容",
  );
  await page.getByRole("button", { name: "版本历史", exact: true }).click();
  await expect(page.locator(".history-list button")).toHaveCount(5);
});

test("stale window save preserves both versions and offers an explicit rebase", async ({
  page,
  context,
}) => {
  await page.goto("/");
  await newProject(page, "冲突验收 · " + Date.now());
  await newEntity(page, "world", "并发条目");
  await body(page, "共同起点");
  const other = await context.newPage();
  await other.goto("/");
  await expect(other.getByLabel("条目标题")).toHaveValue("并发条目");
  await body(page, "第一个窗口先保存");
  await other
    .getByRole("textbox", { name: "正文编辑器" })
    .fill("第二个窗口的未保存文字");
  await other.getByRole("button", { name: "保存", exact: true }).click();
  await expect(other.getByText("项目当前版本", { exact: true })).toBeVisible();
  await expect(other.getByText("你的本地草稿", { exact: true })).toBeVisible();
  await other
    .getByRole("button", { name: "保留我的草稿，基于最新版本继续编辑" })
    .click();
  await expect(
    other.getByRole("textbox", { name: "正文编辑器" }),
  ).toContainText("第二个窗口的未保存文字");
  await other.getByRole("button", { name: "保存", exact: true }).click();
  await expect(other.locator(".save-status")).toContainText("已保存");
  await other.getByRole("button", { name: "版本历史", exact: true }).click();
  await expect(other.locator(".history-list button")).toHaveCount(4);
});

test("visual properties, relationships and moving chapters preserve stable manuscript links", async ({
  page,
}) => {
  await page.goto("/");
  await newProject(page, "树与关系验收 · " + Date.now());
  await newEntity(page, "volume", "第一卷");
  await newEntity(page, "volume", "第二卷");
  await newEntity(page, "chapter", "第一章", "第一卷");
  const projectId = await page.getByLabel("当前项目").inputValue();
  const advanced = page.getByText("高级设置与关联", { exact: true });
  await advanced.click();
  await page.getByLabel("目标", { exact: true }).fill("抵达城门");
  await page.getByLabel("冲突", { exact: true }).fill("城门已封");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await newEntity(page, "manuscript", "第一章正文");
  await body(page, "已有的正文不应因大纲移动而消失。");
  await page.getByRole("button", { name: "故事大纲 3", exact: true }).click();
  await page.getByTitle("第一章", { exact: true }).click();
  await page.getByRole("button", { name: "移动到", exact: true }).click();
  await page.getByLabel("目标条目").selectOption({ label: "第二卷" });
  await page.getByRole("button", { name: "确认", exact: true }).click();
  const all = (
    await (
      await page.request.get("/api/projects/" + projectId + "/entities")
    ).json()
  ).entities;
  const chapter = all.find((e: { title: string }) => e.title === "第一章");
  const volume = all.find((e: { title: string }) => e.title === "第二卷");
  const manuscript = all.find(
    (e: { title: string }) => e.title === "第一章正文",
  );
  expect(chapter.parent_id).toBe(volume.id);
  expect(manuscript.chapter_id).toBe(chapter.id);
  expect(chapter.attributes.goal).toBe("抵达城门");
  const { token } = await (await page.request.get("/api/session")).json();
  const arc = await page.request.post(`/api/projects/${projectId}/entities`, {
    headers: { "X-Workbench-Token": token },
    data: {
      kind: "arc",
      title: "破城之夜",
      parent_id: volume.id,
      status: "Canon",
    },
  });
  expect(arc.ok()).toBeTruthy();
  await newEntity(page, "character", "林舟");
  const storyStates = page.getByRole("region", {
    name: "按故事弧记录的剧情状态",
  });
  await expect(storyStates).toContainText("这张卡还没有剧情状态记录。");
  await expect(
    page.getByRole("button", { name: "属性与关联", exact: true }),
  ).toHaveCount(0);
  await storyStates.getByText("添加状态记录", { exact: true }).click();
  await storyStates
    .getByRole("combobox", { name: "所属故事弧" })
    .selectOption({ label: "破城之夜" });
  await storyStates
    .getByRole("textbox", { name: "弧末状态变化" })
    .fill("留在城内追查友人的去向。");
  await storyStates.getByRole("button", { name: "添加到卡片" }).click();
  await advanced.click();
  await page.getByLabel("动机与目标", { exact: true }).fill("寻找友人");
  await page.getByLabel("关联目标").selectOption({ label: "第一章" });
  await page.getByLabel("关系类型", { exact: true }).fill("出场");
  await page.getByRole("button", { name: "添加关联", exact: true }).click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.locator(".save-status")).toContainText("已保存");
  await page.reload();
  await expect(
    storyStates.getByRole("textbox", { name: "状态变化", exact: true }),
  ).toHaveValue("留在城内追查友人的去向。");
  await advanced.click();
  await expect(page.getByLabel("动机与目标", { exact: true })).toHaveValue(
    "寻找友人",
  );
  await expect(page.locator(".relationship-row")).toContainText("第一章");
});
