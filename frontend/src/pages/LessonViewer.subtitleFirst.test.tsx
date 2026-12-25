import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import { personalLesson } from '../testFixtures/personalLesson'
import LessonViewer from './LessonViewer'

it('explains unavailable audio and still lets the learner start training', () => {
  render(<LessonViewer lesson={{ ...personalLesson, source: 'subtitles', audio_url: null }} />)

  expect(screen.getByText(/reference-audio shadowing/)).toHaveAttribute('role', 'status')
  expect(screen.queryByRole('heading', { name: 'Lesson audio' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Start Training' }))
  expect(screen.getByRole('button', { name: 'Back to lesson' })).toBeInTheDocument()
})

it('preserves the player for a subtitle lesson with audio', () => {
  const view = render(<LessonViewer lesson={{ ...personalLesson, source: 'subtitles', audio_url: '/media/sample.mp3' }} />)

  expect(screen.getByRole('heading', { name: 'Lesson audio' })).toBeInTheDocument()
  expect(view.container.querySelector('audio')).toHaveAttribute('src', expect.stringContaining('/media/sample.mp3'))
  expect(screen.queryByText(/reference-audio shadowing/)).not.toBeInTheDocument()
})
