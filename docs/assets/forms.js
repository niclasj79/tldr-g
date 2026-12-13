(() => {
  for (const form of document.querySelectorAll('form[data-web3forms]')) {
    const status = form.querySelector('[data-form-status]');
    const button = form.querySelector('button[type="submit"]');
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (!form.reportValidity()) return;
      const original = button ? button.textContent : '';
      if (button) {
        button.disabled = true;
        button.textContent = form.dataset.sending || 'Sending...';
      }
      if (status) {
        status.hidden = false;
        status.className = 'form-status';
        status.textContent = form.dataset.sending || 'Sending...';
      }
      try {
        const response = await fetch(form.action, {
          method: 'POST',
          headers: { Accept: 'application/json' },
          body: new FormData(form),
        });
        const data = await response.json().catch(() => ({}));
        if (response.ok && data.success !== false) {
          form.reset();
          if (status) {
            status.className = 'form-status ok';
            status.textContent = form.dataset.success || 'Received. Thank you.';
          }
        } else {
          throw new Error(data.message || 'Submission failed');
        }
      } catch (_err) {
        if (status) {
          status.className = 'form-status err';
          status.textContent =
            form.dataset.error ||
            'Could not send right now. Please email niclas@tldr-g.ai directly.';
        }
      } finally {
        if (button) {
          button.disabled = false;
          button.textContent = original;
        }
      }
    });
  }
})();
