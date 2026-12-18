// Verify both versions once. Scroll only selects which result to show.
(() => {
  const tests = document.getElementById('verdict');
  const {payload, signature, ...header} = JSON.parse(document.getElementById('sample-receipt').textContent);
  const utf8 = new TextEncoder();
  const decode = value => Uint8Array.from(atob(value), character => character.charCodeAt(0));
  const encode = obj => utf8.encode(JSON.stringify(obj));

  async function digest(obj) {
    const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', encode(obj)));
    return 'sha256:' + Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  }

  async function verify() {
    // This signed fixture uses sorted keys and safe integers. Preserve that order in both copies.
    const edited = {...payload, case: 'CR-48'};
    const key = await crypto.subtle.importKey('raw', decode(header.public_key), 'Ed25519', false, ['verify']);
    const [signed, originalHash, editedHash] = await Promise.all([
      crypto.subtle.verify('Ed25519', key, decode(signature), encode(header)),
      digest(payload), digest(edited)
    ]);
    if (!signed || payload.case !== 'CR-47' || originalHash !== header.payload_hash || editedHash === header.payload_hash) {
      throw new Error('Unexpected receipt or signature');
    }
    tests.querySelector('.original small').textContent = '✓ Signature matches';
    tests.querySelector('.edited small').textContent = '× Change detected';
    tests.dataset.checked = 'true';
  }

  verify().catch(() => {
    // Never paint a successful check if the fixture or browser could not be verified.
    for (const note of tests.querySelectorAll('small')) note.textContent = 'Unverified';
    tests.dataset.checked = 'false';
  });
})();
