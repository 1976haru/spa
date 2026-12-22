/* Menu, product options, photos and "load more".  The shop works without this file too. */
(function () {
  var one = function (selector, root) { return (root || document).querySelector(selector); };
  var all = function (selector, root) { return Array.prototype.slice.call((root || document).querySelectorAll(selector)); };

  var menuButton = one('[data-menu]');
  if (menuButton) menuButton.addEventListener('click', function () {
    var open = menuButton.getAttribute('aria-expanded') !== 'true';
    menuButton.setAttribute('aria-expanded', String(open));
    document.body.classList.toggle('menu-open', open);
  });

  var product = one('[data-product]');
  if (product) {
    all('[data-photo]', product).forEach(function (button) {
      button.addEventListener('click', function () {
        var main = one('[data-main]', product);
        main.removeAttribute('srcset');
        main.src = button.dataset.photo;
      });
    });
    all('[data-step]', product).forEach(function (button) {
      button.addEventListener('click', function () {
        var input = one('input[name="quantity"]', product);
        input.value = Math.max(1, (parseInt(input.value, 10) || 1) + parseInt(button.dataset.step, 10));
      });
    });
    var data = one('[data-variants]', product), add = one('[data-add]', product);
    var options = all('[data-option]', product);
    var money = function (cents) { return new Intl.NumberFormat('en-US', { style: 'currency', currency: (window.Shopify && Shopify.currency && Shopify.currency.active) || 'USD' }).format(cents / 100); };
    if (data) options.forEach(function (select) {
      select.addEventListener('change', function () {
        var chosen = options.map(function (item) { return item.value; });
        var variant = JSON.parse(data.textContent).filter(function (item) { return item.options.every(function (value, index) { return value === chosen[index]; }); })[0];
        add.disabled = !(variant && variant.available);
        add.textContent = !variant ? 'Not available' : variant.available ? 'Add to cart' : 'Sold out';
        if (!variant) return;
        one('[data-variant]', product).value = variant.id;
        var price = one('[data-price] .price', product);
        price.textContent = money(variant.price);
        if (variant.compare_at_price > variant.price) {
          var old = document.createElement('s');
          old.textContent = money(variant.compare_at_price);
          price.append(' ', old);
        }
        if (variant.featured_image) { var main = one('[data-main]', product); main.removeAttribute('srcset'); main.src = variant.featured_image.src; }
      });
    });
    var sticky = one('[data-sticky]');
    if (sticky && add && 'IntersectionObserver' in window) {
      new IntersectionObserver(function (entries) { sticky.hidden = entries[0].isIntersecting || add.disabled; }).observe(add);
      one('[data-sticky-add]').addEventListener('click', function () { add.click(); });
    }
  }

  var related = one('[data-related]');
  if (related && !related.children.length) fetch(related.dataset.related).then(function (reply) { return reply.text(); }).then(function (text) {
    var fresh = new DOMParser().parseFromString(text, 'text/html').querySelector('[data-related]');
    if (fresh) related.innerHTML = fresh.innerHTML;
  }).catch(function () {});

  var sort = one('[data-sort]');
  if (sort) sort.addEventListener('change', function () { sort.form.submit(); });

  document.addEventListener('click', function (event) {
    var more = event.target.closest && event.target.closest('[data-more]');
    if (!more) return;
    event.preventDefault();
    fetch(more.href).then(function (reply) { return reply.text(); }).then(function (text) {
      var page = new DOMParser().parseFromString(text, 'text/html');
      all('[data-products] > *', page).forEach(function (card) { one('[data-products]').append(document.importNode(card, true)); });
      var next = page.querySelector('[data-more]');
      if (next) more.href = next.getAttribute('href'); else more.remove();
    }).catch(function () { window.location = more.href; });
  });
})();
