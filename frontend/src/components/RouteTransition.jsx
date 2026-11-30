import { useLayoutEffect, useRef } from 'react';
import { gsap } from 'gsap';

/**
 * The wrapper stays mounted across hash routes; only the existing page content
 * changes. GSAP never owns navigation or form state.
 */
export default function RouteTransition({ routeKey, children }) {
  const rootRef = useRef(null);

  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const context = gsap.context(() => {
      gsap.fromTo(root, { autoAlpha: 0, y: 12 }, {
        autoAlpha: 1, y: 0, duration: 0.3, ease: 'power2.out',
        clearProps: 'opacity,visibility,transform', overwrite: 'auto',
      });
      const cards = [...root.querySelectorAll('.panel')].slice(0, 6);
      if (cards.length) gsap.fromTo(cards, { autoAlpha: 0, y: 8 }, {
        autoAlpha: 1, y: 0, duration: 0.26, delay: 0.04, stagger: 0.04,
        ease: 'power2.out', clearProps: 'opacity,visibility,transform', overwrite: 'auto',
      });
    }, root);
    return () => context.revert();
  }, [routeKey]);

  return <div ref={rootRef} className="route-content min-w-0 flex-1">{children}</div>;
}
