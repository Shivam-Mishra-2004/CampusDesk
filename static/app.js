document.addEventListener('DOMContentLoaded', () => {
  const search = document.querySelector('[data-request-search]');
  const items = [...document.querySelectorAll('[data-request-item]')];
  const filterButtons = [...document.querySelectorAll('[data-filter]')];
  const empty = document.querySelector('.no-filter-results');
  let activeFilter = 'all';

  function updateRequests() {
    const query = (search?.value || '').trim().toLowerCase();
    let shown = 0;
    items.forEach((item) => {
      const matchesFilter = activeFilter === 'all' || (activeFilter === 'escalated' ? item.dataset.escalated === 'true' : item.dataset.status === activeFilter);
      const matchesSearch = !query || (item.dataset.search || item.textContent).toLowerCase().includes(query);
      item.hidden = !(matchesFilter && matchesSearch);
      if (!item.hidden) shown += 1;
    });
    if (empty) empty.hidden = shown > 0;
  }

  search?.addEventListener('input', updateRequests);
  filterButtons.forEach((button) => button.addEventListener('click', () => {
    activeFilter = button.dataset.filter;
    filterButtons.forEach((candidate) => candidate.classList.toggle('active', candidate === button));
    updateRequests();
  }));

  const subject = document.querySelector('#subject');
  const count = document.querySelector('[data-subject-count]');
  const updateCount = () => { if (count && subject) count.textContent = String(subject.value.length); };
  subject?.addEventListener('input', updateCount);
  updateCount();

  const files = document.querySelector('#documents');
  const fileNames = document.querySelector('[data-file-names]');
  files?.addEventListener('change', () => {
    if (!fileNames) return;
    const chosen = [...files.files];
    const total = chosen.reduce((sum, file) => sum + file.size, 0);
    fileNames.textContent = chosen.length
      ? `${chosen.length} file${chosen.length === 1 ? '' : 's'} selected · ${(total / 1024 / 1024).toFixed(1)} MB`
      : 'No files selected';
    fileNames.classList.toggle('file-too-large', total > 8 * 1024 * 1024);
  });
});
