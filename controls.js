// Progressive enhancement: normal POST and native form controls work without this script.
for (const form of document.forms) {
  const fields = form.elements;
  if (form.method !== 'post') continue;
  const password = fields.namedItem('password');
  if (password) {
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'field-tool';
    toggle.textContent = 'Показать пароль';
    toggle.setAttribute('aria-pressed','false');
    password.closest('label').after(toggle);
    toggle.onclick = () => {
      const show = password.type === 'password';
      password.type = show ? 'text' : 'password';
      toggle.textContent = show ? 'Скрыть пароль' : 'Показать пароль';
      toggle.setAttribute('aria-pressed', String(show));
    };
  }
  for (const file of form.querySelectorAll('input[type=file]')) {
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.className = 'field-tool';
    clear.textContent = 'Убрать файл';
    clear.hidden = true;
    file.closest('label').after(clear);
    file.onchange = () => {clear.hidden = !file.files.length;};
    clear.onclick = () => {
      file.value = '';
      clear.hidden = true;
      file.dispatchEvent(new Event('input', {bubbles:true}));
      file.focus();
    };
  }
  const check = () => {
    if (fields.period_from) {
      fields.period_to.min = fields.period_from.value;
      fields.work_text.setCustomValidity(fields.work_text.value.trim() || fields.work.files.length || fields.url.value.trim()
        ? '' : 'Вставьте фрагмент работы, выберите файл или добавьте ссылку.');
    }
    for (const el of form.querySelectorAll('textarea[required], input[type=text][required]')) {
      el.setCustomValidity(el.value && !el.value.trim() ? 'Введите текст.' : '');
    }
  };
  form.addEventListener('input', check);
  form.addEventListener('change', check);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (form.getAttribute('aria-busy') === 'true') return;
    check();
    if (!form.reportValidity()) return;
    const isAI = form.action.endsWith('/analyze');
    let status = form.querySelector('[role=status]');
    if (!status) {
      status = document.createElement('p');
      status.setAttribute('role','status');
      form.append(status);
    }
    const data = new FormData(form);
    const submit = event.submitter;
    if (submit) submit.disabled = true;
    form.setAttribute('aria-busy','true');
    status.textContent = isAI ? 'Модель проверяет материалы…' : 'Отправляем…';
    try {
      const response = await fetch(form.action,{method:'POST',body:data,headers:{'X-DegreeOS-Form':'1'}});
      if (!response.ok) {
        status.textContent = response.headers.get('content-type')?.startsWith('text/plain')
          ? await response.text() : 'Не удалось отправить форму. Проверьте введённые данные.';
        if (password) {password.focus();password.select();}
        return;
      }
      if (!response.redirected) throw Error('redirect');
      if (!isAI) {location.assign(response.url);return;}
      const page = new DOMParser().parseFromString(await response.text(),'text/html');
      const report = page.querySelector('#analysis details');
      if (!report) throw Error('report');
      report.open = true;
      const section = form.closest('#analysis');
      section.querySelector('details')?.remove();
      section.append(report);
      status.textContent = 'Разбор готов. Ответ модели сохранён.';
    } catch {
      status.textContent = 'Ответ сервера не получен. Проверьте соединение и состояние заявки.';
    } finally {
      form.removeAttribute('aria-busy');
      if (submit) submit.disabled = false;
    }
  });
}
