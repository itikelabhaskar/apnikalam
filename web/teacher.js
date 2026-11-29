const $ = (id) => document.getElementById(id);
let classroom;
let savingAssignment = false;
let sessionEpoch = 0;
let loadSerial = 0;
function el(tag, text) {
  const n = document.createElement(tag);
  if (text) n.textContent = text;
  return n;
}
async function api(url, body) {
  const r = await fetch(
    url,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const j = await r.json();
  if (!r.ok) throw new Error(j.detail);
  return j;
}
function run(fn) {
  return async (e) => {
    e?.preventDefault();
    try {
      await fn();
    } catch (ex) {
      $("message").textContent = ex.message;
    }
  };
}
function question(q = { text: "", glossary: [] }) {
  const box = el("div");
  box.className = "question-form";
  const label = el("label", "Question text"),
    input = el("textarea");
  input.required = true;
  input.maxLength = 1000;
  input.value = q.text;
  label.append(input);
  const gl = el("label", "Exact word list - one spelling per line"),
    list = el("textarea");
  list.rows = 4;
  list.value = q.glossary.map((g) => g.literal + " | " + g.label).join("\n");
  gl.append(list);
  const remove = el("button", "Remove question");
  remove.type = "button";
  remove.onclick = () => box.remove();
  box.append(label, gl, remove);
  $("questions").append(box);
}
async function load() {
  const session = sessionEpoch,
    serial = ++loadSerial;
  const current = () => session === sessionEpoch && serial === loadSerial;
  let updated, submissions;
  try {
    updated = await api("/api/teacher/classroom");
    if (!current()) return;
    submissions = await api("/api/teacher/submissions");
    if (!current()) return;
  } catch (error) {
    if (!current()) return;
    throw error;
  }
  const source = $("family").value;
  const roster = new Map(
    Array.from($("pupils").querySelectorAll("input"), (c) => [
      c.value,
      c.checked,
    ]),
  );
  classroom = updated;
  $("login").hidden = true;
  $("desk").hidden = false;
  $("inbox").replaceChildren();
  if (!submissions.length)
    $("inbox").textContent =
      "No answers submitted yet. Approved work will appear here.";
  for (const s of submissions) {
    const a = el(
      "a",
      s.snapshot.pupil.name +
        " · " +
        s.snapshot.assignment.title +
        " · Version " +
        s.snapshot.assignment.version +
        " · " +
        s.receipt +
        " · Revision " +
        s.contentRevision,
    );
    a.href = "/teacher/print/" + encodeURIComponent(s.id);
    a.className = "inbox-item";
    $("inbox").append(a);
  }
  $("pupils").replaceChildren();
  for (const p of classroom.pupils) {
    const label = el("label");
    label.className = "check";
    const checkbox = el("input");
    checkbox.type = "checkbox";
    checkbox.value = p.id;
    checkbox.checked = roster.get(p.id) ?? !roster.size;
    label.append(checkbox, document.createTextNode(p.name + " · " + p.class));
    $("pupils").append(label);
  }
  $("assignments").replaceChildren();
  $("family").replaceChildren();
  const initial = el("option", "New assignment");
  initial.value = "";
  $("family").append(initial);
  for (const a of classroom.assignments) {
    $("assignments").append(
      el(
        "p",
        a.title +
          " · Version " +
          a.version +
          " · " +
          a.questions.length +
          " questions",
      ),
    );
    for (const pupilId of a.pupils) {
      const pupil = classroom.pupils.find((p) => p.id === pupilId);
      const link = el(
        "a",
        "Open writing link · " + (pupil?.name || "Assigned learner"),
      );
      link.href =
        "/?assignment=" +
        encodeURIComponent(a.id) +
        "&pupil=" +
        encodeURIComponent(pupilId);
      link.target = "_blank";
      link.rel = "noopener";
      const line = el("p");
      line.append(link);
      $("assignments").append(line);
    }
    const option = el("option", a.title + " · Version " + a.version);
    option.value = a.id;
    $("family").append(option);
  }
  $("family").value = source;
  if (!$("questions").children.length) question();
}
$("login-form").onsubmit = run(async () => {
  await api("/api/teacher/login", { password: $("password").value });
  $("password").value = "";
  await load();
});
$("logout").onclick = run(async () => {
  const session = ++sessionEpoch;
  ++loadSerial;
  await api("/api/teacher/logout", {});
  if (session !== sessionEpoch) return;
  $("desk").hidden = true;
  $("login").hidden = false;
  $("inbox").replaceChildren();
  $("password").focus();
});
$("refresh").onclick = run(load);
$("add-question").onclick = () => question();
$("family").onchange = () => {
  const a = classroom.assignments.find((a) => a.id === $("family").value);
  $("questions").replaceChildren();
  if (a) {
    $("title").value = a.title;
    $("subject").value = a.subject;
    a.questions.forEach(question);
    for (const c of $("pupils").querySelectorAll("input"))
      c.checked = a.pupils.includes(c.value);
  } else {
    $("title").value = "";
    $("subject").value = "";
    for (const c of $("pupils").querySelectorAll("input")) c.checked = true;
    question();
  }
};
$("assignment-form").onsubmit = run(async () => {
  if (savingAssignment) return;
  const source = $("family").value;
  const old = classroom.assignments.find((a) => a.id === source);
  const questions = [...$("questions").children].map((box) => {
    const areas = box.querySelectorAll("textarea");
    return {
      text: areas[0].value,
      glossary: areas[1].value
        .split("\n")
        .filter((x) => x.trim())
        .map((x) => {
          const [literal, ...label] = x.split("|");
          return {
            literal: literal.trim(),
            label: label.join("|").trim() || literal.trim(),
          };
        }),
    };
  });
  savingAssignment = true;
  const submit = $("assignment-form").querySelector(".primary");
  submit.disabled = true;
  try {
    const result = await api("/api/teacher/assignments", {
      family: old?.family,
      title: $("title").value,
      subject: $("subject").value,
      questions,
      pupils: [...$("pupils").querySelectorAll("input:checked")].map(
        (c) => c.value,
      ),
    });
    $("message").textContent = "Assignment saved. Version " + result.version;
    await load();
    if ($("family").value === source) $("family").value = result.id;
  } finally {
    savingAssignment = false;
    submit.disabled = false;
  }
});
$("pupil-form").onsubmit = run(async () => {
  await api("/api/teacher/pupils", {
    name: $("pupil-name").value,
    class: $("pupil-class").value,
  });
  $("pupil-form").reset();
  $("message").textContent = "Student added.";
  await load();
});
$("login-form").querySelector("button").disabled = false;
run(async () => {
  const c = await api("/api/classroom");
  $("demo").textContent = c.demoPassword
    ? "Fictional demo classroom password: " + c.demoPassword
    : "Enter your school's teacher password.";
  try {
    await load();
  } catch (e) {
    if (!e.message.includes("लॉगिन")) throw e;
  }
})();
