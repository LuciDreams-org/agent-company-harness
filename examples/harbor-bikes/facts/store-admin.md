# Store admin and public pages

1. The online store admin is at `https://store.example.com/admin`. Agents never use the admin screen.
2. The product catalog export is `exports/catalog.csv` (name, frame sizes, use, product page URL). It is the
   only source of product facts.
3. Product pages are at `https://store.example.com/products/<product-slug>`.
4. The contact page is `https://store.example.com/contact`. Point shoppers there; never give a phone number.
5. Stock levels come from the store's read-only export, `exports/stock.csv`.
