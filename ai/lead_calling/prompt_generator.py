"""
Excel Data -> AI Prompt.

Turns a structured Lead (Name, Service, Budget, City, Company, Remarks) and
optional Campaign agent script into the prompt the AI calling agent uses on
the call: a system prompt with full context, a personalised opening line, and
relevant qualifying questions instead of one generic script for every lead.
"""

from __future__ import annotations

from typing import Optional

from .schemas import AIPromptPreview, Campaign, Lead

SERVICE_QUESTIONS: dict[str, list[str]] = {
    "website development": [
        "Do you already have a domain and hosting, or should we include that?",
        "Is this a new website or a redesign of an existing one?",
        "How many pages or key sections do you expect (Home, About, Services, etc.)?",
        "Do you need e-commerce / online payment functionality?",
        "What's your ideal timeline to go live?",
    ],
    "website": [
        "Do you already have a domain and hosting, or should we include that?",
        "Is this a new website or a redesign of an existing one?",
        "Do you need an admin panel or e-commerce features?",
        "What's your ideal timeline to go live?",
    ],
    "mobile app development": [
        "Is this for Android, iOS, or both?",
        "Do you have wireframes or a reference app in mind?",
        "Will the app need a backend/admin panel as well?",
        "What's your target launch timeline?",
    ],
    "digital marketing": [
        "Which platforms are you most interested in — Google, Meta, or both?",
        "Do you have past campaign data we can review?",
        "What's the primary goal — leads, sales, or brand awareness?",
    ],
    "seo": [
        "Do you have an existing website that needs ranking improvement?",
        "Which keywords or locations matter most to your business?",
        "Have you worked with an SEO agency before?",
    ],
    "esign": [
        "Roughly how many documents do you send for signature each month?",
        "Do you need Aadhaar eSign, DSC-based signing, or both?",
        "Will this integrate with an existing CRM or document system?",
    ],
}

GENERIC_QUESTIONS = [
    "What exactly are you looking to achieve with this service?",
    "Do you have a budget range and timeline in mind?",
    "Have you already spoken to other vendors for this?",
]


def _questions_for_service(service: str | None) -> list[str]:
    if not service:
        return GENERIC_QUESTIONS
    service_key = service.strip().lower()
    for key, questions in SERVICE_QUESTIONS.items():
        if key in service_key or service_key in key:
            return questions
    return GENERIC_QUESTIONS


def build_prompt(lead: Lead, campaign: Optional[Campaign] = None) -> AIPromptPreview:
    """Build the structured AI prompt for a single lead."""

    service = lead.service or "our services"
    city = f" in {lead.city}" if lead.city else ""
    company = f" from {lead.company}" if lead.company else ""
    budget_line = f" They mentioned a budget of {lead.budget}." if lead.budget else ""
    remarks_line = f" Previous remarks: {lead.remarks}." if lead.remarks else ""
    campaign_script = (
        f" Additional campaign instructions: {campaign.ai_agent_script.strip()}"
        if campaign and campaign.ai_agent_script and campaign.ai_agent_script.strip()
        else ""
    )

    context = {
        "lead_name": lead.name,
        "company": lead.company,
        "service": lead.service,
        "budget": lead.budget,
        "location": lead.city,
        "email": lead.email,
        "remarks": lead.remarks,
        "campaign_name": campaign.name if campaign else None,
    }

    system_prompt = (
        "You are a polite, professional AI voice assistant from Sofzenix making an "
        f"outbound call to {lead.name}{company}, a lead who enquired about {service}{city}."
        f"{budget_line}{remarks_line}{campaign_script} "
        "Speak naturally, listen actively, do not read questions verbatim like a script, "
        "and adapt based on the lead's responses. Your goal is to qualify requirement, "
        "budget, timeline, and interest, and either book a follow-up call, schedule an "
        "appointment, or politely close the lead if they are not interested or ask to opt out."
    )

    opening_line = (
        f"Hello {lead.name}, this is the AI assistant from Sofzenix. "
        f"We received your enquiry regarding {service}. Is this a convenient time to speak?"
    )

    return AIPromptPreview(
        lead_id=lead.id,
        system_prompt=system_prompt,
        opening_line=opening_line,
        key_questions=_questions_for_service(lead.service),
        context=context,
    )
