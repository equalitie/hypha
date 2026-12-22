{% load i18n wagtailadmin_tags %}{% base_url_setting as base_url %}

{% blocktrans %}Hello,{% endblocktrans %}

{% blocktrans %}It seems you are trying to log in to the {{ ORG_LONG_NAME }}'s Grant Programs & Opportunities website, but we could not find an account associated with the email address provided. Check if you have entered the correct email or create a new account.{% endblocktrans %}

{% if ORG_EMAIL %}
{% blocktrans %}If you have any questions or need assistance, please contact us at {{ ORG_EMAIL }}.{% endblocktrans %}
{% endif %}

{% blocktrans %}Kind Regards,
{% endblocktrans %}

--
{{ ORG_LONG_NAME }}
https://equalit.ie
