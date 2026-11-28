const catalog = JSON.parse(document.querySelector('#config').dataset.catalog);
const fields = document.querySelector('main form').elements;
function choices(select, items) {
  select.replaceChildren(...items.map(item => new Option(item, item)));
}
function criterion() {
  document.querySelector('#criterion').textContent = catalog.skills[fields.skill.value];
}
function skills() {
  choices(fields.skill, catalog.courses[fields.kind.value]?.[fields.course.value] || Object.keys(catalog.skills));
  criterion();
}
function courses() {
  const list = catalog.courses[fields.kind.value];
  document.querySelector('#course').hidden = !list;
  choices(fields.course, Object.keys(list || {}));
  skills();
}
function format() {
  const team = fields.format.value === 'Командная работа';
  document.querySelector('#team').hidden = !team;
  fields.others.required = team;
}
fields.kind.onchange = courses;
fields.course.onchange = skills;
fields.skill.onchange = criterion;
fields.format.onchange = format;
courses();
format();
