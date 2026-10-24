"""Explicit public pages/assets; never expose arbitrary local files or private photos."""
PUBLIC_FILES = {
    '/': 'landing.html', '/about': 'landing.html', '/about/': 'landing.html',
    '/prototype': 'index.html', '/prototype/': 'index.html',
    '/concept': 'concept.html', '/concept/': 'concept.html',
    '/pilot-requests': 'pilot-requests.html',
    '/public/site.css': 'site.css', '/public/site.js': 'site.js',
    '/public/economics.js': 'economics.js',
    '/public/example-query.jpg': 'public-assets/example-query.jpg',
    '/public/example-reference.jpg': 'public-assets/example-reference.jpg',
    '/public/concept.js': 'concept.js', '/public/pilot-requests.js': 'pilot-requests.js',
    '/public/backpack.jpg': 'public-assets/backpack.jpg',
    '/public/search.webp': 'public-assets/search.webp',
    '/public/route.webp': 'public-assets/route.webp',
    '/public/compare.webp': 'public-assets/compare.webp',
}
