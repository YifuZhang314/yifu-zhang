export interface AcademicEvent {
  title: string;
  shortName?: string;
  type: 'Conference' | 'Workshop';
  status: 'Upcoming' | 'Past' | 'Attended';
  dateLabel: string;
  startDate: string;
  location: string;
  url: string;
  presentation?: string;
}

export const academicEvents: readonly AcademicEvent[] = [
  {
    title:
      '3rd Workshop on Gradient Flows for Sampling, Inference, and Learning',
    type: 'Workshop',
    status: 'Past',
    dateLabel: '23–25 November 2026',
    startDate: '2026-11-23',
    location: '170 Queen’s Gate, Imperial College London',
    url: 'https://gradientflows.com/',
    presentation: 'Poster presentation',
  },
  {
    title:
      'Emerging Numerical Linear Algebra Research Gathering for Exchanging Developments',
    shortName: 'ENLARGED',
    type: 'Workshop',
    status: 'Attended',
    dateLabel: '14 September 2026',
    startDate: '2026-09-14',
    location: 'Rutherford Appleton Laboratory, Harwell',
    url: 'https://www.numerical.rl.ac.uk/events/numerical-linear-algebra-workshop/',
  },
  {
    title: 'Operator approaches to dynamics – new connections',
    shortName: 'OMDW01',
    type: 'Workshop',
    status: 'Attended',
    dateLabel: '17–21 August 2026',
    startDate: '2026-08-17',
    location: 'Isaac Newton Institute, Cambridge',
    url: 'https://www.newton.ac.uk/event/omdw01/',
  },
];
