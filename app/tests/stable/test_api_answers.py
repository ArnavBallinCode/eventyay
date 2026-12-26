import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django_scopes import scope

from eventyay.base.models import (
    Answer,
    Review,
    SpeakerProfile,
    Submission,
    SubmissionStates,
    TalkQuestion,
    TalkQuestionTarget,
    TalkQuestionVariant,
    User,
)


@pytest.fixture
def answers_url(event, team):
    return f'/api/v1/organizers/{event.organizer.slug}/events/{event.slug}/answers/'


@pytest.mark.django_db
def test_answer_list_batches_target_codes_and_options(authenticated_client, answers_url, event, user):
    with scope(event=event):
        question = TalkQuestion.objects.create(event=event, question='Equipment', variant=TalkQuestionVariant.MULTIPLE)
        screen = question.options.create(answer='Screen', position=2)
        table = question.options.create(answer='Table', position=1)
        submission_type = event.submission_types.first()
        draft = Submission.objects.create(
            event=event, title='Draft', submission_type=submission_type, state=SubmissionStates.DRAFT
        )
        answer = Answer.objects.create(question=question, submission=draft, answer='Table, Screen')
        answer.options.add(screen, table)
        imported = TalkQuestion.objects.create(event=event, question='Imported', is_imported=True)
        Answer.objects.create(question=imported, submission=draft, answer='Hidden')

    # Warm up the endpoint before comparing query counts.
    assert authenticated_client.get(answers_url).status_code == 200
    with CaptureQueriesContext(connection) as one:
        single = authenticated_client.get(answers_url).json()['results']
    assert single == [
        {
            'id': answer.pk,
            'question': question.pk,
            'answer': 'Table, Screen',
            'answer_file': None,
            'submission': draft.code,
            'person': None,
            'review': None,
            'options': [table.pk, screen.pk],
        }
    ]

    with scope(event=event):
        speaker = TalkQuestion.objects.create(event=event, question='Bio', target=TalkQuestionTarget.SPEAKER)
        reviewer = TalkQuestion.objects.create(event=event, question='Notes', target=TalkQuestionTarget.REVIEWER)
        expected = [(draft.code, None, None, [table.pk, screen.pk])]
        talks = [
            Submission.objects.create(event=event, title=f'Talk {i}', submission_type=submission_type) for i in range(4)
        ]
        for talk in talks:
            Answer.objects.create(question=question, submission=talk, answer='Screen').options.add(screen)
            expected.append((talk.code, None, None, [screen.pk]))
        for i in range(5):
            person = User.objects.create_user(email=f'speaker{i}@example.com')
            Answer.objects.create(question=speaker, person=person, answer=f'Bio {i}')
            expected.append((None, person.code, None, []))
        review = Review.objects.create(submission=talks[0], user=user)
        Answer.objects.create(question=reviewer, review=review, answer='Notes')
        expected.append((None, None, review.pk, []))

    with CaptureQueriesContext(connection) as many:
        rows = authenticated_client.get(answers_url).json()['results']
    assert [(row['submission'], row['person'], row['review'], row['options']) for row in rows] == expected
    assert len(many) == len(one)


@pytest.mark.django_db
@pytest.mark.parametrize('suffix', ['', '[]'])
def test_answer_list_flex_fields(authenticated_client, answers_url, event, user, suffix):
    with scope(event=event):
        SpeakerProfile.objects.create(event=event, user=user, display_name='Event name')
        question = TalkQuestion.objects.create(
            event=event, question='Meal', target=TalkQuestionTarget.SPEAKER, variant=TalkQuestionVariant.CHOICES
        )
        option = question.options.create(answer='Vegan')
        answer = Answer.objects.create(question=question, person=user, answer='Vegan')
        answer.options.add(option)

    expand = ['person', 'options', 'question'] if suffix else 'person,options,question'
    response = authenticated_client.get(answers_url, {f'expand{suffix}': expand})
    (row,) = response.json()['results']
    assert row['person']['code'] == user.code
    assert row['person']['fullname'] == 'Event name'
    assert row['question']['id'] == question.pk
    assert row['options'] == [{'id': option.pk, 'answer': {'en': 'Vegan'}, 'position': 0}]

    response = authenticated_client.get(
        answers_url, {f'fields{suffix}': 'id,person,options', f'omit{suffix}': 'options'}
    )
    assert response.json()['results'] == [{'id': answer.pk, 'person': user.code}]
