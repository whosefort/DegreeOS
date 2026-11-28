const catalog = JSON.parse(document.querySelector('#config').dataset.catalog);
const fields = document.querySelector('main form').elements;
const label = item => catalog.labels?.[item] ?? item;
function choices(select, items) {
  select.replaceChildren(...items.map(item => new Option(label(item), item)));
}
function criterion() {
  document.querySelector('#criterion').textContent = label(catalog.skills[fields.skill.value] ?? '');
}
function skills() {
  const allowed = catalog.courses[fields.kind.value]?.[fields.course.value];
  choices(fields.skill, catalog.tree[fields.direction.value].filter(skill => !allowed || allowed.includes(skill)));
  criterion();
}
function directions() {
  const allowed = catalog.courses[fields.kind.value]?.[fields.course.value];
  choices(fields.direction, Object.keys(catalog.tree).filter(name =>
    !allowed || catalog.tree[name].some(skill => allowed.includes(skill))));
  skills();
}
function courses() {
  const list = catalog.courses[fields.kind.value];
  document.querySelector('#course').hidden = !list;
  choices(fields.course, Object.keys(list || {}));
  directions();
}
function format() {
  const team = fields.format.value === 'Командная работа';
  document.querySelector('#team').hidden = !team;
  fields.others.required = team;
}
fields.kind.onchange = courses;
fields.course.onchange = directions;
fields.direction.onchange = skills;
fields.skill.onchange = criterion;
fields.format.onchange = format;
courses();
format();
if (catalog.selected) {
  fields.kind.value = 'Другой проект';
  courses();
  fields.direction.value = Object.keys(catalog.tree).find(name => catalog.tree[name].includes(catalog.selected));
  skills();
  fields.skill.value = catalog.selected;
  criterion();
}

document.querySelector('#prefill').addEventListener('click', () => {
  const example = catalog.example;
  fields.kind.value = example.kind;
  courses();
  fields.direction.value = example.direction;
  skills();
  fields.skill.value = example.skill;
  criterion();
  fields.format.value = example.format;
  format();
  for (const name of ['project','claim','others','fragment','work_text']) {
    fields[name].value = example[name];
  }
  fields.period_from.value = '2026-11';
  fields.period_to.value = '2026-11';
  fields.period_from.dispatchEvent(new Event('input', {bubbles:true}));
  fields.project.focus();
});
