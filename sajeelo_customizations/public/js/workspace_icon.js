document.addEventListener("DOMContentLoaded", function() {
    // Wait until sidebar items are rendered
    const interval = setInterval(() => {
        const accountingItem = document.querySelector('a[item-icon="accounting"] .sidebar-item-icon');
        if (accountingItem) {
            clearInterval(interval);

            // Remove existing SVG
            const svg = accountingItem.querySelector('svg');
            if (svg) svg.remove();

            // Add PNG image
            const img = document.createElement('img');
            img.src = '/files/accounting.png'; // or '/assets/custom_theme/images/accounting.png'
            img.style.width = '24px';  // adjust size
            img.style.height = '24px';
            img.style.verticalAlign = 'middle';

            accountingItem.appendChild(img);
        }
    }, 500); // repeat until sidebar is loaded
});