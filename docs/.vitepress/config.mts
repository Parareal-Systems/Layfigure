import { defineConfig } from 'vitepress'

export default defineConfig({
  title: 'Layfigure',
  description: 'Characters, clothes, hair, posing and animation for Blender',
  cleanUrls: true,
  themeConfig: {
    nav: [
      { text: 'Guide', link: '/guide/getting-started' },
      { text: 'Shortcuts', link: '/guide/shortcuts' },
    ],
    sidebar: [
      {
        text: 'Start here',
        items: [
          { text: 'Getting started', link: '/guide/getting-started' },
          { text: 'Finding your way around', link: '/guide/the-sidebar' },
        ],
      },
      {
        text: 'Build a character',
        items: [
          { text: 'Load characters and scenes', link: '/guide/content' },
          { text: 'Shape the body', link: '/guide/shaping' },
          { text: 'Clothes, hair and more', link: '/guide/wearables' },
          { text: 'Skins and colours', link: '/guide/textures' },
        ],
      },
      {
        text: 'Pose and animate',
        items: [
          { text: 'Poses and hands', link: '/guide/poses' },
          { text: 'Drag Pose', link: '/guide/drag-pose' },
          { text: 'The marionette', link: '/guide/marionette' },
          { text: 'Walking', link: '/guide/walking' },
          { text: 'Sit, kneel, lie down', link: '/guide/postures' },
          { text: 'Speech and lip sync', link: '/guide/speech' },
        ],
      },
      {
        text: 'Reference',
        items: [
          { text: 'Keyboard shortcuts', link: '/guide/shortcuts' },
          { text: 'Tips and troubleshooting', link: '/guide/troubleshooting' },
        ],
      },
    ],
    search: { provider: 'local' },
    outline: { level: [2, 3] },
  },
})
