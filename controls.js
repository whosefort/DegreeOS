// Progressive enhancement: normal POST and native form controls work without this script.
const UI = {
  en: {
    show: 'Show password', hide: 'Hide password', removeFile: 'Remove file',
    fragment: 'Paste a fragment of your work, choose a file or add a link.',
    required: 'Enter text.', sending: 'Sending…', reviewing: 'The model is checking the materials…',
    failed: 'Could not submit the form. Check the data you entered.',
    done: 'Review ready. The model response is saved.',
    noReply: 'No response from the server. Check your connection and the state of the application.',
    missing: 'Fill in the highlighted fields:',
    section: 'section',
  },
  ru: {
    show: 'Показать пароль', hide: 'Скрыть пароль', removeFile: 'Убрать файл',
    fragment: 'Вставьте фрагмент работы, выберите файл или добавьте ссылку.',
    required: 'Введите текст.', sending: 'Отправляем…', reviewing: 'Модель проверяет материалы…',
    failed: 'Не удалось отправить форму. Проверьте введённые данные.',
    done: 'Разбор готов. Ответ модели сохранён.',
    noReply: 'Ответ сервера не получен. Проверьте соединение и состояние заявки.',
    missing: 'Заполните выделенные поля:',
    section: 'раздел',
  },
};
const L = UI[document.documentElement.lang] || UI.en;
for (const form of document.forms) {
  const fields = form.elements;
  if (form.method !== 'post') continue;
  // The AI review posts normally: the server redirects to #analysis, which scrolls there.
  if (form.action.endsWith('/analyze')) continue;
  const password = fields.namedItem('password');
  if (password) {
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'field-tool';
    toggle.textContent = L.show;
    toggle.setAttribute('aria-pressed','false');
    password.closest('label').after(toggle);
    toggle.onclick = () => {
      const show = password.type === 'password';
      password.type = show ? 'text' : 'password';
      toggle.textContent = show ? L.hide : L.show;
      toggle.setAttribute('aria-pressed', String(show));
    };
  }
  for (const file of form.querySelectorAll('input[type=file]')) {
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.className = 'field-tool';
    clear.textContent = L.removeFile;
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
        ? '' : L.fragment);
    }
    for (const el of form.querySelectorAll('textarea[required], input[type=text][required]')) {
      el.setCustomValidity(el.value && !el.value.trim() ? L.required : '');
    }
  };
  form.addEventListener('input', check);
  form.addEventListener('change', check);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (form.getAttribute('aria-busy') === 'true') return;
    check();
    const invalid = [...form.querySelectorAll('input,select,textarea')]
      .filter(el => el.willValidate && !el.checkValidity());
    for (const el of form.querySelectorAll('[aria-invalid=true]')) el.removeAttribute('aria-invalid');
    let status = form.querySelector('[role=status]');
    if (!status) {
      status = document.createElement('p');
      status.setAttribute('role','status');
      form.append(status);
    }
    if (invalid.length) {
      for (const el of invalid) el.setAttribute('aria-invalid','true');
      const first = invalid[0];
      const field = first.closest('fieldset') || first.closest('label') || first;
      const title = (field.querySelector('legend') || field.querySelector('label') || field).textContent.trim().split('\n')[0];
      status.textContent = L.missing + ' ' + [...new Set(invalid.map(el => {
        const box = el.closest('label') || el;
        return box.textContent.trim().split('\n')[0] || L.section;
      }))].join(', ');
      field.scrollIntoView({behavior: 'smooth', block: 'center'});
      first.focus({preventScroll: true});
      return;
    }
    const data = new FormData(form);
    const submit = event.submitter;
    if (submit) submit.disabled = true;
    form.setAttribute('aria-busy','true');
    status.textContent = L.sending;
    try {
      const response = await fetch(form.action,{method:'POST',body:data,headers:{'X-DegreeOS-Form':'1'}});
      if (!response.ok) {
        status.textContent = response.headers.get('content-type')?.startsWith('text/plain')
          ? await response.text() : L.failed;
        if (password) {password.focus();password.select();}
        return;
      }
      if (!response.redirected) throw Error('redirect');
      location.assign(response.url);
    } catch {
      status.textContent = L.noReply;
    } finally {
      form.removeAttribute('aria-busy');
      if (submit) submit.disabled = false;
    }
  });
}

async function refreshReview() {
  const current = document.querySelector('#analysis[data-pending="1"]');
  if (!current) return;
  try {
    const response = await fetch(location.pathname + location.search, {cache: 'no-store'});
    if (!response.ok) throw new Error('review status');
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const next = page.querySelector('#analysis');
    if (!next) {
      location.reload();
      return;
    }
    if (next.dataset.pending === '0') {
      current.replaceWith(next);
      return;
    }
  } catch {
    // A transient network error should not stop status updates.
  }
  setTimeout(refreshReview, 3000);
}
setTimeout(refreshReview, 3000);
